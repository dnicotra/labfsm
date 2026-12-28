"""The client side of the UI server's API, for :meth:`labfsm.Tree.connect` with an
``http://`` address.

A tree joined this way has the same directory of :class:`~labfsm.proxies.RemoteMachine`
views as one on the bus, fed by ``/api/v1/ws`` (``docs/reference/ui-api.md``) instead of the
machines' publications. Sequence numbers, snapshots and liveness are the server's business:
here a machine is as good as the last message about it, and DEAD while the server is out of
reach.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import logging
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, cast

from .errors import (
    BusUnreachable,
    CommandRejected,
    CommandTimeout,
    DistError,
    MachineDead,
    TransportClosed,
    TransportError,
    UnknownMachine,
    UnknownParameter,
)
from .messages import (
    CommandMsg,
    CommandReply,
    MachineMeta,
    ParamValue,
    StateMsg,
    WhyReply,
)
from .ownership import Ownership
from .proxies import DEAD, DEFAULT_TIMEOUT, UNKNOWN, Directory, RemoteMachine, raise_for_reply

if TYPE_CHECKING:
    from websockets.asyncio.client import ClientConnection

    from .transport.base import Transport

__all__ = ["ApiDirectory", "ApiLink", "ApiOwnership"]

log = logging.getLogger("labfsm.client")

RETRY = 1.0
"""Seconds between two attempts to reach the server."""
GRACE = 5.0
"""Seconds a reply may take beyond the timeout that the server applies to the machine."""


class ApiError(TransportError):
    """The server refused an operation; the callers turn it into the error it stands for."""

    def __init__(self, error_type: str, error: str) -> None:
        super().__init__(error)
        self.error_type = error_type
        self.error = error


def raise_api_error(err: ApiError, cmd: CommandMsg, state: str) -> None:
    """Raise the exception that the same command would have raised on the bus.

    Args:
        err: The server's refusal.
        cmd: The command refused.
        state: The machine's state, for the message.
    """
    simple: dict[str, type[Exception]] = {
        "CommandTimeout": CommandTimeout,
        "UnknownMachine": UnknownMachine,
        "UnknownParameter": UnknownParameter,
        "PermissionError": CommandRejected,  # read-only server, expert action
    }
    if err.error_type in simple:
        raise simple[err.error_type](err.error) from None
    etype, text = err.error_type, err.error
    if etype == "RemoteError" and ": " in text:  # "<type of the original>: <its message>"
        etype, text = text.split(": ", 1)
    reply = CommandReply(id=cmd.id, ok=False, new_state=state, error_type=etype, error_msg=text)
    raise_for_reply(reply, cmd)


class ApiLink:
    """The WebSocket to the server: connects, reconnects, matches replies to requests. It has
    the lifecycle of a :class:`~labfsm.transport.base.Transport`, but is none: there is no bus."""

    def __init__(self, url: str, user: str, initial_connect_timeout: float | None = None) -> None:
        """
        Args:
            url: ``http://host:port`` of the UI server, with its path behind a proxy.
            user: Name to act as.
            initial_connect_timeout: Seconds to wait for the first connection (``None``: wait
                forever).
        """
        self.url = url.rstrip("/")
        self.user = user
        """Name the server knows this client by."""
        self.initial_connect_timeout = initial_connect_timeout
        self.directory: ApiDirectory | None = None
        self._ws: ClientConnection | None = None
        self._task: asyncio.Task[None] | None = None
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._closing = False

    @property
    def connected(self) -> bool:
        """Whether the server is in reach."""
        return self._ws is not None

    async def connect(self) -> None:
        """Connect, and keep reconnecting until :meth:`close`.

        Raises:
            BusUnreachable: no connection within ``initial_connect_timeout``.
            TransportError: the server answered, but not as a labfsm UI server.
        """
        if self._task is not None:
            return
        self._closing = False
        up: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._task = asyncio.create_task(self._run(up))
        try:
            async with asyncio.timeout(self.initial_connect_timeout):
                await up
        except TimeoutError:
            await self.close()
            raise BusUnreachable(self.url) from None
        except BaseException:
            await self.close()
            raise

    async def close(self) -> None:
        """Disconnect."""
        task, self._task = self._task, None
        self._closing = True
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _run(self, up: asyncio.Future[None]) -> None:
        try:
            from websockets.asyncio.client import connect
            from websockets.exceptions import InvalidStatus, WebSocketException
        except ImportError:
            up.set_exception(
                ImportError("http:// addresses need the 'client' extra: pip install labfsm[client]")
            )
            return
        address = "ws" + self.url.removeprefix("http") + "/api/v1/ws"
        while True:
            try:
                # one attempt at a time: `async for ... in connect()` would back off to a minute
                async with connect(address, max_size=None, open_timeout=5) as ws:
                    await self._session(ws, up)
            except InvalidStatus as err:
                status = err.response.status_code
                if not up.done() and 400 <= status < 500:
                    up.set_exception(
                        TransportError(f"{self.url} is no labfsm UI server: it answered {status}")
                    )
                    return
                log.debug("%s answered %d", self.url, status)
            except (OSError, TimeoutError, WebSocketException, DistError) as err:
                log.debug("connection to %s: %s", self.url, err)
            except Exception:
                log.exception("connection to %s failed", self.url)
            await asyncio.sleep(RETRY)

    async def _session(self, ws: ClientConnection, up: asyncio.Future[None]) -> None:
        hello = json.loads(await ws.recv())
        self._ws = ws
        reader = asyncio.create_task(self._read(ws))
        try:
            if hello["local"]:
                self.user = hello["user"]
            else:
                self.user = await self.request("user", user=self.user)
            if self.directory is not None:
                self.directory.connected(hello["machines"])
            log.info("connected to %s as %s", self.url, self.user)
            if not up.done():
                up.set_result(None)
            await reader
        finally:
            self._ws = None
            reader.cancel()
            if self.directory is not None and not self._closing:
                self.directory.lost()

    async def _read(self, ws: ClientConnection) -> None:
        try:
            await self._receive(ws)
        finally:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(TransportClosed(f"connection to {self.url} lost"))
            self._pending.clear()

    async def _receive(self, ws: ClientConnection) -> None:
        async for text in ws:
            try:
                msg = json.loads(text)
                if msg["type"] == "reply":
                    fut = self._pending.pop(msg["id"], None)
                    if fut is None or fut.done():
                        continue
                    if msg["ok"]:
                        fut.set_result(msg["result"])
                    else:
                        fut.set_exception(ApiError(msg["error_type"], msg["error"]))
                elif self.directory is not None:
                    self.directory.receive(msg)
            except Exception:
                log.exception("bad message from %s", self.url)

    async def request(self, op: str, *, timeout: float = DEFAULT_TIMEOUT, **fields: Any) -> Any:
        """Run an operation of the API and return its result.

        Args:
            op: Name of the operation.
            timeout: Seconds the server waits for the machine.
            **fields: Fields of the operation.

        Raises:
            ApiError: the server refused.
            TransportClosed: not connected, or no longer.
            CommandTimeout: no reply.
        """
        ws = self._ws
        if ws is None:
            raise TransportClosed(f"not connected to {self.url}")
        rid = next(self._ids)
        text = json.dumps({"op": op, "id": rid, "timeout": timeout, **fields})
        fut = self._pending[rid] = asyncio.get_running_loop().create_future()
        try:
            from websockets.exceptions import ConnectionClosed

            try:
                async with asyncio.timeout(timeout + GRACE):
                    await ws.send(text)
                    return await fut
            except ConnectionClosed as err:
                raise TransportClosed(f"connection to {self.url} lost") from err
            except TimeoutError as err:
                raise CommandTimeout(f"{self.url} did not answer {op!r}") from err
        finally:
            self._pending.pop(rid, None)


class ApiMachine(RemoteMachine):
    """A machine as the server describes it."""

    directory: ApiDirectory

    def __init__(self, directory: ApiDirectory, name: str) -> None:
        """
        Args:
            directory: The directory that tracks this machine.
            name: Full machine name.
        """
        super().__init__(directory, name)
        self._fetching: dict[str, bool] = {}
        """Large parameters being fetched; true if they changed again meanwhile."""

    async def _start(self) -> None:
        if not self.directory.link.connected:
            self.mark_dead(f"no connection to {self.directory.link.url}")
            return  # asked for on reconnection
        await self.directory.watch([self.name])

    async def _stop(self) -> None:
        return

    def receive(self, msg: dict[str, Any]) -> None:
        """Apply a message about this machine.

        Args:
            msg: A ``machine``, ``state`` or ``params`` message.
        """
        kind = msg["type"]
        if kind != "params":
            self.state = msg["state"]
            self.owner = msg["owner"]
            self.excluded = list(msg["excluded"])
            self.manual = msg["manual"]
            self.allowed_events = list(msg["allowed_events"])
        if kind == "machine":
            if msg.get("meta") is not None:
                self.meta = MachineMeta.model_validate(msg["meta"])
            self.params = {}
            self._apply_params(msg["params"], keep_large=False)
            self.alive = self.synced = self.state not in (DEAD, UNKNOWN)
            self._ready.set()
            self._notify({DEAD: "dead", UNKNOWN: "unknown"}.get(self.state, "resync"))
        elif kind == "state":
            self.last_transition = StateMsg(
                machine=self.name,
                state=self.state,
                seq=0,
                ts=msg["ts"],
                owner=self.owner,
                excluded=self.excluded,
                manual=self.manual,
                allowed_events=self.allowed_events,
                event=msg["event"],
                source=msg["source"],
                sender=msg["sender"],
            )
            self._notify("state")
        else:
            self.changed_params = self._apply_params(msg["params"], keep_large=True)
            if self.changed_params:
                self._notify("param")

    def _apply_params(self, params: dict[str, Any], *, keep_large: bool) -> tuple[str, ...]:
        """Take the values over; large ones, which come without, are fetched first."""
        changed = []
        for name, p in params.items():
            large = "size" in p
            if large:
                self._fetch(name)
                if keep_large:
                    continue  # the old value stands until the new one is here
            self.params[name] = _param_value(p, omitted=large)
            changed.append(name)
        return tuple(changed)

    def _fetch(self, name: str) -> None:
        if name in self._fetching:
            self._fetching[name] = True
            return
        self._fetching[name] = False
        self.directory._spawn(self._fetch_large(name))

    async def _fetch_large(self, name: str) -> None:
        try:
            while True:
                self._fetching[name] = False
                p = await self.directory.link.request("get", machine=self.name, param=name)
                if not self.alive:
                    return
                self.params[name] = await asyncio.to_thread(_param_value, p)
                self.changed_params = (name,)
                self._notify("param")
                if not self._fetching[name]:
                    return
        except (TransportError, CommandTimeout) as err:
            log.warning("%s: could not fetch %s: %s", self.name, name, err)
        finally:
            del self._fetching[name]

    async def command(self, cmd: CommandMsg, timeout: float = DEFAULT_TIMEOUT) -> CommandReply:
        """Send ``cmd`` through the server and return its (successful) reply.

        Args:
            cmd: The command message.
            timeout: Seconds to wait for the machine's reply.
        """
        fields: dict[str, Any]
        if cmd.kind == "event":
            op, fields = "send", {"event": cmd.event, "args": cmd.kwargs}
        elif cmd.kind == "set":
            op, fields = "set", dict(cmd.kwargs)
        else:
            op, fields = "control", {"action": cmd.event, "args": cmd.kwargs}
        result = await self._request(op, cmd, timeout, fields)
        if cmd.kind == "event":
            return CommandReply(id=cmd.id, ok=True, new_state=result)
        return CommandReply(id=cmd.id, ok=True, new_state=self.state, result=result)

    async def why(self, event: str | None, timeout: float = DEFAULT_TIMEOUT) -> WhyReply:
        """See :meth:`labfsm.MachineHandle.why`.

        Args:
            event: Event name (``None``: every event that a rule fires).
            timeout: Seconds to wait for the machine's reply.
        """
        cmd = CommandMsg(machine=self.name, event=event or "")
        return WhyReply.model_validate(await self._request("why", cmd, timeout, {"event": event}))

    async def _request(
        self, op: str, cmd: CommandMsg, timeout: float, fields: dict[str, Any]
    ) -> Any:
        if self.state == DEAD:
            raise MachineDead(f"{self.name} is DEAD")
        link = self.directory.link
        try:
            return await link.request(op, machine=self.name, timeout=timeout, **fields)
        except ApiError as err:
            raise_api_error(err, cmd, self.state)
        except TransportClosed as err:
            raise MachineDead(f"{self.name} is unreachable: {err}") from err


def _param_value(p: dict[str, Any], omitted: bool = False) -> ParamValue:
    return ParamValue.of(
        p["value"], quality=p["quality"], ts=p["ts"], error=p["error"], omitted=omitted
    )


class ApiDirectory(Directory):
    """The machines, as the server tells of them."""

    def __init__(self, link: ApiLink) -> None:
        """
        Args:
            link: The connection to the server.
        """
        super().__init__(cast("Transport", link))
        self.link = link
        self.announced: set[str] = set()
        link.directory = self

    async def start(self) -> None:
        """Nothing to do: the link brings the messages."""

    async def close(self) -> None:
        """Stop what is still running."""
        for task in list(self._pending):
            task.cancel()

    def get(self, name: str) -> RemoteMachine:
        """The view of ``name``, asking the server for it if needed.

        Args:
            name: Full machine name.
        """
        remote = self.remotes.get(name)
        if remote is None:
            remote = self.remotes[name] = ApiMachine(self, name)
            self._spawn(remote._start())
        return remote

    def known_machines(self) -> list[str]:
        """Every machine the server knows, plus every tracked one."""
        return sorted(self.announced | set(self.remotes))

    async def watch(self, names: list[str]) -> None:
        """Ask the server for these machines and their changes.

        Args:
            names: Full machine names.
        """
        with contextlib.suppress(TransportClosed, CommandTimeout):  # asked again on reconnection
            await self.link.request("watch", machines=names)

    def connected(self, names: Iterable[str]) -> None:
        """The link is up (again).

        Args:
            names: The machines the server knows.
        """
        if self.remotes:
            self._spawn(self.watch(list(self.remotes)))
        for name in names:
            self._announce(name)

    def lost(self) -> None:
        """The link is down: nothing is known about the machines any more."""
        for remote in list(self.remotes.values()):
            remote.mark_dead(f"no connection to {self.link.url}")

    def _announce(self, name: str) -> None:
        if name in self.announced:
            return
        self.announced.add(name)
        for fn in list(self._name_listeners):
            try:
                fn(name)
            except Exception:
                log.exception("name listener failed for %s", name)

    def receive(self, msg: dict[str, Any]) -> None:
        """Pass a message on to the machine it is about.

        Args:
            msg: Any message but a reply.
        """
        if msg["type"] == "announced":
            self._announce(msg["machine"])
        elif msg["type"] in ("machine", "state", "params"):
            remote = self.remotes.get(msg["machine"])
            if remote is not None:
                cast(ApiMachine, remote).receive(msg)


class ApiOwnership(Ownership):
    """Take and release through the server, which holds and renews the leases."""

    def __init__(self, link: ApiLink, directory: ApiDirectory) -> None:
        """
        Args:
            link: The connection to the server.
            directory: Knows the machines' owners.
        """
        super().__init__(cast("Transport", link))
        self.link = link
        self.directory = directory
        self._taken: set[str] = set()
        self._left: dict[str, str | None] = {}
        """Who owned a machine after its latest release here (a parent's owner)."""

    async def start(self) -> None:
        """Nothing to do."""

    async def close(self) -> None:
        """Release what this client took, which the server would keep renewing."""
        for name in list(self._taken):
            with contextlib.suppress(TransportError, CommandRejected, CommandTimeout, MachineDead):
                async with asyncio.timeout(2):
                    await self.release(name, self.link.user)

    def effective_owner(self, machine: str) -> str | None:
        """The machine's owner, as far as known.

        Args:
            machine: Full machine name.
        """
        if machine in self._left:
            return self._left.pop(machine)
        return self.directory.get(machine).owner

    async def take(
        self,
        machine: str,
        user: str,
        *,
        force: bool = False,
        renew: bool = True,
        ttl: float | None = None,
    ) -> None:
        """Take ownership.

        Args:
            machine: Full machine name.
            user: Must be the user this client acts as.
            force: Take it even from another owner (local view only).
            renew: Must be true: the server renews the lease until it is released.
            ttl: Not supported.
        """
        if not renew or ttl is not None:
            raise CommandRejected("a UI server gives no leases of a fixed duration")
        await self._ask("take", machine, user, force=force)
        self._taken.add(machine)

    async def release(self, machine: str, user: str, *, force: bool = False) -> None:
        """Release ownership.

        Args:
            machine: Full machine name.
            user: Must be the user this client acts as.
            force: Release another user's (always so in the local view, never elsewhere).
        """
        self._left[machine] = await self._ask("release", machine, user)
        self._taken.discard(machine)

    async def _ask(self, op: str, machine: str, user: str, **fields: Any) -> Any:
        if user != self.link.user:
            raise CommandRejected(f"connected to {self.link.url} as {self.link.user}, not {user}")
        try:
            return await self.link.request(op, machine=machine, **fields)
        except ApiError as err:
            raise_api_error(err, CommandMsg(machine=machine, event=op), "")
