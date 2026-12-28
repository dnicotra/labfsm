"""The tree for programs that do not run on ``asyncio``: scripts, Streamlit, Qt, notebooks.

:class:`SyncTree` runs an ordinary :class:`~labfsm.Tree` in a thread of its own and offers
its calls as plain ones. Reading a state or a value is immediate, since the tree keeps them
up to date; sending a command waits for the reply.
"""

from __future__ import annotations

import asyncio
import queue
import threading
from collections.abc import Callable, Coroutine, Iterator
from typing import Any, TypeVar

from .messages import MachineMeta, WhyReply
from .proxies import DEFAULT_TIMEOUT, MachineHandle, ParamView
from .tree import Change, Tree

__all__ = ["SyncHandle", "SyncParam", "SyncTree"]

T = TypeVar("T")
Runner = Callable[[Coroutine[Any, Any, Any]], Any]


class SyncTree:
    """A :class:`~labfsm.Tree` for code without ``async``::

        with SyncTree.connect("http://labpc:8080") as tree:
            heater = tree.get("LAB::Heater")
            heater.send("switch_on")
            print(heater.state, heater.params["temperature"].value)

    It may be used from several threads.
    """

    def __init__(self, tree: Tree) -> None:
        """Start ``tree`` and wait until it is up.

        Args:
            tree: A tree not started yet, from :meth:`Tree.connect` or :meth:`Tree.local`.
        """
        self.tree = tree
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever, name="labfsm-tree", daemon=True
        )
        self._thread.start()
        self._closed = False
        try:
            self._run(tree.start())
        except BaseException:
            self._stop()
            raise

    @classmethod
    def connect(
        cls, url: str, *, user: str | None = None, initial_connect_timeout: float | None = 5.0
    ) -> SyncTree:
        """Join a running tree as a client.

        Args:
            url: ``http://host:8080`` or ``nats://host:4222``, as for :meth:`Tree.connect`.
            user: Name to act as (default: ``user@host``).
            initial_connect_timeout: Seconds to wait for the first connection (``None``: wait
                forever).
        """
        return cls(Tree.connect(url, user=user, initial_connect_timeout=initial_connect_timeout))

    def _run(self, coro: Coroutine[Any, Any, T]) -> T:
        if self._closed:
            coro.close()
            raise RuntimeError("the tree is closed")
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        try:
            return future.result()
        except BaseException:
            future.cancel()  # Ctrl+C while waiting; no effect once it is done
            raise

    def _stop(self) -> None:
        self._closed = True
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join()
        self._loop.close()

    def close(self) -> None:
        """Close the tree and end its thread. Loops over :meth:`watch` end too."""
        if not self._closed:
            try:
                self._run(self.tree.close())
            finally:
                self._stop()

    def __enter__(self) -> SyncTree:
        """``with SyncTree.connect(...) as tree:``."""
        return self

    def __exit__(self, *exc: object) -> None:
        """Close the tree.

        Args:
            *exc: The exception details, if any (not suppressed).
        """
        self.close()

    @property
    def user(self) -> str:
        """Name the tree acts as."""
        return self.tree.user

    def get(self, name: str) -> SyncHandle:
        """A handle on machine ``"DOMAIN::Name"``. Keep it: it stays up to date.

        Args:
            name: Full machine name.
        """
        return SyncHandle(self._run(self.tree.get(name)), self._run)

    def names(self, wait: float | None = None) -> list[str]:
        """Every machine known, as :meth:`Tree.names`.

        Args:
            wait: Seconds to listen for machines first (default: 1.2 heartbeat periods).
        """
        return self._run(self.tree.names(wait))

    def take(self, name: str, *, force: bool = False) -> None:
        """Take ownership of ``name``.

        Args:
            name: Full machine name.
            force: Take it even from another owner.
        """
        self._run(self.tree.take(name, force=force))

    def release(self, name: str, *, force: bool = False) -> None:
        """Release ownership of ``name``.

        Args:
            name: Full machine name.
            force: Release it even if another user owns it.
        """
        self._run(self.tree.release(name, force=force))

    def watch(self, pattern: str = "*") -> Iterator[Change]:
        """Follow machines, as :meth:`Tree.watch`: ``for change in tree.watch("PSU::*")``.
        Blocks between changes, so a window needs it in a thread.

        Args:
            pattern: Full machine name, or a glob on it.
        """
        changes: queue.Queue[Change | None] = queue.Queue()

        async def pump() -> None:
            try:
                async for change in self.tree.watch(pattern):
                    changes.put(change)
            finally:
                changes.put(None)

        if self._closed:
            raise RuntimeError("the tree is closed")
        task = asyncio.run_coroutine_threadsafe(pump(), self._loop)
        try:
            while True:
                try:
                    change = changes.get(timeout=0.5)  # wakes up: lets Ctrl+C through on Windows
                except queue.Empty:
                    if self._closed:
                        return
                    continue
                if change is None:
                    return
                yield change
        finally:
            if not self._closed:
                task.cancel()


class SyncHandle:
    """A :class:`~labfsm.MachineHandle` for code without ``async``."""

    def __init__(self, handle: MachineHandle, run: Runner) -> None:
        """
        Args:
            handle: The handle.
            run: Runs a coroutine in the tree's thread and returns its result.
        """
        self.handle = handle
        self._run = run
        self.name = handle.name
        self.params = SyncParams(handle, run)
        """``handle.params["voltage"]``: a :class:`SyncParam`."""

    @property
    def state(self) -> str:
        """The current state."""
        return self.handle.state

    @property
    def owner(self) -> str | None:
        """The effective owner."""
        return self.handle.owner

    @property
    def allowed_events(self) -> list[str]:
        """Events the state allows now."""
        return self.handle.allowed_events

    @property
    def manual(self) -> bool:
        """Whether the machine is in manual mode."""
        return self.handle.manual

    @property
    def meta(self) -> MachineMeta | None:
        """The machine's static description."""
        return self.handle.meta

    def is_(self, *states: str) -> bool:
        """Whether the machine is in one of ``states``.

        Args:
            *states: State ids.
        """
        return self.handle.is_(*states)

    def send(self, event: str, timeout: float = DEFAULT_TIMEOUT, **kwargs: Any) -> str | None:
        """Send an event and wait for the machine's verdict; returns the new state.

        Args:
            event: Event name.
            timeout: Seconds to wait.
            **kwargs: Event arguments.
        """
        state: str | None = self._run(self.handle.send(event, timeout, **kwargs))
        return state

    def abort(self, timeout: float = DEFAULT_TIMEOUT) -> bool:
        """Interrupt the running command.

        Args:
            timeout: Seconds to wait.
        """
        return bool(self._run(self.handle.abort(timeout)))

    def control(self, action: str, timeout: float = DEFAULT_TIMEOUT, **kwargs: Any) -> Any:
        """Run an administrative action.

        Args:
            action: Action name.
            timeout: Seconds to wait.
            **kwargs: Its arguments.
        """
        return self._run(self.handle.control(action, timeout, **kwargs))

    def why(self, event: str | None = None, timeout: float = DEFAULT_TIMEOUT) -> WhyReply:
        """Why an event happens, or does not.

        Args:
            event: Event name (``None``: every event that a rule fires).
            timeout: Seconds to wait.
        """
        reply: WhyReply = self._run(self.handle.why(event, timeout))
        return reply

    def wait_for(self, *states: str, timeout: float = 5.0) -> str:
        """Wait until the machine is in one of ``states``.

        Args:
            *states: State ids.
            timeout: Most seconds to wait.
        """
        return str(self._run(self.handle.wait_for(*states, timeout=timeout)))


class SyncParams:
    """The parameters of a :class:`SyncHandle`: by name, or all in a loop."""

    def __init__(self, handle: MachineHandle, run: Runner) -> None:
        """
        Args:
            handle: The machine's handle.
            run: Runs a coroutine in the tree's thread.
        """
        self._handle = handle
        self._run = run

    def __getitem__(self, name: str) -> SyncParam:
        """The parameter called ``name``.

        Args:
            name: Parameter name.
        """
        return SyncParam(self._handle.params[name], self._run)

    def __iter__(self) -> Iterator[SyncParam]:
        """Every parameter."""
        return iter([SyncParam(p, self._run) for p in self._handle.params])


class SyncParam:
    """One parameter: its last value, and :meth:`set`."""

    def __init__(self, view: ParamView, run: Runner) -> None:
        """
        Args:
            view: The parameter.
            run: Runs a coroutine in the tree's thread.
        """
        self._view = view
        self._run = run
        self.name = view.name

    @property
    def value(self) -> Any:
        """Last known value."""
        return self._view.value

    @property
    def quality(self) -> str:
        """``ok``, ``error``, ``inactive`` or ``stale``."""
        return self._view.quality

    @property
    def error(self) -> str | None:
        """Error message when the quality is ``error``."""
        return self._view.error

    @property
    def ts(self) -> float:
        """Time of the last value."""
        return self._view.ts

    def set(self, value: Any, timeout: float = DEFAULT_TIMEOUT) -> Any:
        """Write a setting; returns the accepted value.

        Args:
            value: The new value.
            timeout: Seconds to wait.
        """
        return self._run(self._view.set(value, timeout))
