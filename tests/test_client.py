"""``Tree.connect("http://...")`` and ``SyncTree``: the tree through the UI server."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest

from labfsm import (
    ArgumentRejected,
    CommandRejected,
    DomainRuntime,
    MachineDead,
    NotOwner,
    RemoteError,
    SettingRejected,
    SyncTree,
    TransitionNotAllowed,
    Tree,
)
from labfsm.errors import BusUnreachable, TransportError
from labfsm.transport import make_transport
from labfsm.transport.memory import MemoryBus
from labfsm.ui.app import UIServers, serve_ui

from .conftest import _free_port
from .helpers import eventually
from .test_ui import base
from .test_ui_api import Late, Oven

NAME = "D::oven"


async def serve(runtime: DomainRuntime, port: int = 0, **kwargs: Any) -> UIServers:
    return await serve_ui(runtime, "127.0.0.1", port or _free_port(), _free_port(), **kwargs)


@pytest.fixture
async def bus() -> MemoryBus:
    return MemoryBus()


@pytest.fixture
async def runtime(bus: MemoryBus) -> AsyncIterator[DomainRuntime]:
    runtime = DomainRuntime(bus.transport(), [Oven], hb_interval=0.1)
    await runtime.start()
    yield runtime
    await runtime.stop()


@pytest.fixture
async def ui(runtime: DomainRuntime) -> AsyncIterator[UIServers]:
    servers = await serve(runtime)
    await eventually(lambda: NAME in servers.bridge.names())
    yield servers
    await servers.stop()


@pytest.fixture
async def tree(ui: UIServers) -> AsyncIterator[Tree]:
    async with Tree.connect(base(ui), user="alice", initial_connect_timeout=5) as tree:
        yield tree


async def test_same_handle_as_on_the_bus(tree: Tree) -> None:
    assert await tree.names(wait=0) == [NAME]
    oven = await tree.get(NAME)
    assert oven.state == "off" and oven.allowed_events == ["start"]
    assert oven.meta is not None and oven.meta.signature("start").startswith("start(minutes: int")
    assert await oven.send("start", minutes=3) == "on"
    assert oven.state == "on"  # the change came before the reply
    assert await oven.params["power"].set(7) == 7.0
    await oven.wait_param("power", lambda v: v == 7.0)
    assert (await oven.why("stop")).events[0].event == "stop"
    assert await oven.abort() is False
    await oven.control("manual", on=True)
    await eventually(lambda: oven.manual)


async def test_same_errors_as_on_the_bus(tree: Tree) -> None:
    oven = await tree.get(NAME)
    with pytest.raises(TransitionNotAllowed):
        await oven.send("stop")
    with pytest.raises(ArgumentRejected):
        await oven.send("start")
    with pytest.raises(SettingRejected, match="range"):
        await oven.params["power"].set(1000)
    with pytest.raises(CommandRejected, match="local view"):
        await oven.control("force_state", state="on")
    await oven.send("start", minutes=1)
    with pytest.raises(RemoteError, match="no heat") as err:
        await oven.send("fail")
    assert (err.value.error_type, err.value.error_msg) == ("RuntimeError", "no heat")
    nobody = await tree.get("X::nobody")
    assert nobody.state == "DEAD"
    with pytest.raises(MachineDead):
        await nobody.send("start")


async def test_ownership(tree: Tree, ui: UIServers) -> None:
    async with Tree.connect(base(ui), user="bob") as other:
        await tree.take(NAME)
        oven = await other.get(NAME)
        assert oven.owner == "alice"
        with pytest.raises(NotOwner):
            await oven.send("start", minutes=1)
        with pytest.raises(NotOwner):
            await other.take(NAME)
        await tree.release(NAME)
        await other.take(NAME)
        with pytest.raises(CommandRejected, match="as bob, not carol"):
            await other.take(NAME, "carol")
    # closing the tree gave it back
    assert ui.bridge.ownership.effective_owner(NAME) is None


async def test_watch_and_later_machines(tree: Tree, bus: MemoryBus) -> None:
    seen: list[Any] = []

    async def follow() -> None:
        async for change in tree.watch():
            seen.append((change.machine, change.kind, change.state, change.event))

    task = asyncio.create_task(follow())
    late = DomainRuntime(bus.transport(), [Late], hb_interval=0.1)
    try:
        await eventually(lambda: (NAME, "snapshot", "off", None) in seen)
        await late.start()
        await eventually(lambda: ("E::late", "snapshot", "idle", None) in seen)
        await (await tree.get("E::late")).send("go")
        await eventually(lambda: ("E::late", "state", "busy", "go") in seen)
        await late.stop(graceful=False)
        await eventually(lambda: any(s[:2] == ("E::late", "dead") for s in seen))
    finally:
        task.cancel()
        await late.stop()


async def test_large_values_arrive_whole(tree: Tree, runtime: DomainRuntime) -> None:
    oven = await tree.get(NAME)
    for n in (20000, 30000):  # a second one, over the first
        values = [float(i) for i in range(n)]
        runtime.machine(NAME).profile = values
        assert await oven.wait_param("profile", lambda v, n=n: len(v) == n) == values
    async with Tree.connect("http" + str(tree.transport.url)[4:]) as fresh:  # type: ignore[attr-defined]
        await (await fresh.get(NAME)).wait_param("profile", lambda v: len(v) == 30000)


async def test_server_restart(runtime: DomainRuntime, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("labfsm.client.RETRY", 0.05)
    port = _free_port()
    servers = await serve(runtime, port)
    async with Tree.connect(f"http://127.0.0.1:{port}/", user="alice") as tree:
        oven = await tree.get(NAME)
        await servers.stop()
        await eventually(lambda: oven.state == "DEAD")
        assert oven.params["power"].quality == "stale"
        with pytest.raises(MachineDead):
            await oven.send("start", minutes=1)
        servers = await serve(runtime, port)
        try:
            await oven.wait_for("off", timeout=5)
            assert await oven.send("start", minutes=1) == "on"
        finally:
            await servers.stop()


async def test_local_view_and_read_only(runtime: DomainRuntime) -> None:
    servers = await serve(runtime, read_only=True)
    try:
        await eventually(lambda: NAME in servers.bridge.names())
        async with Tree.connect(base(servers), user="alice") as tree:
            with pytest.raises(CommandRejected, match="read-only"):
                await (await tree.get(NAME)).send("start", minutes=1)
        async with Tree.connect(base(servers, local=True), user="alice") as expert:
            assert expert.user.startswith("local@")
            await (await expert.get(NAME)).control("force_state", state="on")
            await expert.take(NAME)
    finally:
        await servers.stop()


async def test_wrong_addresses(ui: UIServers) -> None:
    url = f"http://127.0.0.1:{_free_port()}"
    with pytest.raises(BusUnreachable, match="cannot reach the UI server at"):
        await Tree.connect(url, initial_connect_timeout=0.3).start()
    with pytest.raises(TransportError, match="no labfsm UI server"):
        await Tree.connect(base(ui) + "/elsewhere").start()
    with pytest.raises(ValueError, match="machines need a bus"):
        make_transport(base(ui))


async def test_command_line_through_the_ui_server(ui: UIServers) -> None:
    async def labfsm(*args: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "labfsm.cli", *args, "--bus", base(ui),
            stdout=asyncio.subprocess.PIPE,
        )  # fmt: skip
        out, _ = await proc.communicate()
        assert proc.returncode == 0
        return out.decode()

    assert NAME in json.loads(await labfsm("tree", "--json"))
    assert "on" in await labfsm("send", NAME, "start", "minutes=2")


# -- without asyncio --------------------------------------------------------------------------


@pytest.fixture
def sync() -> Iterator[SyncTree]:
    with SyncTree(Tree.local(Oven, hb_interval=0.1)) as tree:
        yield tree


def test_sync_tree(sync: SyncTree) -> None:
    oven = sync.get(NAME)
    assert oven.state == "off" and oven.is_("off")
    assert oven.send("start", minutes=1) == "on"
    assert oven.params["power"].set(3) == 3.0
    assert {p.name for p in oven.params} == {"power", "label", "profile"}
    with pytest.raises(ArgumentRejected):
        oven.send("stop", nonsense=1)
    sync.take(NAME)
    assert oven.owner == sync.user
    sync.release(NAME)
    assert oven.wait_for("on") == "on"
    for change in sync.watch(NAME):
        assert change.kind == "snapshot" and change.state == "on"
        break


def test_sync_tree_closing_ends_a_watch() -> None:
    tree = SyncTree(Tree.local(Oven, hb_interval=0.1))
    seen = []
    started = threading.Event()

    def follow() -> None:
        for change in tree.watch():
            seen.append(change)
            started.set()

    thread = threading.Thread(target=follow)
    thread.start()
    assert started.wait(5)
    tree.close()
    tree.close()  # again: nothing happens
    thread.join(5)
    assert not thread.is_alive() and seen
    with pytest.raises(RuntimeError, match="closed"):
        tree.get(NAME)


def test_sync_tree_that_cannot_connect_leaves_no_thread() -> None:
    before = threading.active_count()
    with pytest.raises(BusUnreachable):
        SyncTree.connect(f"http://127.0.0.1:{_free_port()}", initial_connect_timeout=0.2)
    assert threading.active_count() == before


async def test_sync_tree_over_http(ui: UIServers) -> None:
    def script() -> str | None:
        with SyncTree.connect(base(ui), user="alice") as tree:
            return tree.get(NAME).send("start", minutes=5)

    assert await asyncio.to_thread(script) == "on"
