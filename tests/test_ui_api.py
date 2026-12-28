"""The public API, ``/api/v1``: what ``docs/reference/ui-api.md`` promises, tested as a client
that is not the built-in UI would use it."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from statemachine import State

from labfsm import Change, DistributedStateMachine, DomainRuntime, Monitored, Setting, Tree
from labfsm.transport.memory import MemoryBus
from labfsm.ui.app import UIServers, serve_ui

from .conftest import _free_port
from .helpers import eventually
from .test_ui import WS, base

APP = "http://localhost:5173"  # someone's own web app
OVEN = "/machines/D::oven"


class Oven(DistributedStateMachine, domain="D", name="oven"):
    off = State(initial=True)
    on = State()
    start = off.to(on)
    stop = on.to(off)
    fail = on.to(off)

    power = Setting(float, range=(0, 100), default=5.0)
    label = Setting(str, default="")
    profile = Monitored(list)

    def on_start(self, minutes: int, program: str = "bake") -> None:
        self.label = f"{program} {minutes}"

    def on_fail(self) -> None:
        raise RuntimeError("no heat")


class Late(DistributedStateMachine, domain="E", name="late"):
    idle = State(initial=True)
    busy = State()
    go = idle.to(busy)
    done = busy.to(idle)


@pytest.fixture
async def bus() -> MemoryBus:
    return MemoryBus()


@pytest.fixture
async def ui(bus: MemoryBus) -> AsyncIterator[UIServers]:
    runtime = DomainRuntime(bus.transport(), [Oven], hb_interval=0.1)
    await runtime.start()
    servers = await serve_ui(
        runtime, "127.0.0.1", _free_port(), _free_port(), allowed_origins=[APP + "/"]
    )
    try:
        yield servers
    finally:
        await servers.stop()
        await runtime.stop()


@pytest.fixture
async def http(ui: UIServers) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(base_url=base(ui) + "/api/v1") as client:
        await eventually(lambda: "D::oven" in ui.bridge.names())
        yield client


async def test_http_reads(http: httpx.AsyncClient, ui: UIServers) -> None:
    info = (await http.get(base(ui) + "/api/v1")).json()
    assert info == {
        "api": 1,
        "user": "ui@127.0.0.1",
        "local": False,
        "read_only": False,
        "machines": ["D::oven"],
    }
    [short] = (await http.get("/machines")).json()
    assert short["machine"] == "D::oven" and short["state"] == "off" and "meta" not in short
    full = (await http.get(OVEN)).json()
    assert full["allowed_events"] == ["start"]
    assert full["params"]["power"]["value"] == 5.0
    assert [a["name"] for a in full["meta"]["event_args"]["start"]] == ["minutes", "program"]
    assert "<svg" in (await http.get(OVEN + "/diagram.svg")).text


async def test_http_commands(http: httpx.AsyncClient) -> None:
    r = await http.post(OVEN + "/events/start", json={"minutes": 3})
    assert r.status_code == 200 and r.json() == {"result": "on"}
    assert (await http.post(OVEN + "/events/stop")).json() == {"result": "off"}  # no body
    r = await http.put(OVEN + "/params/power", json={"value": 7})
    assert r.json() == {"result": 7.0}
    why = (await http.get(OVEN + "/why", params={"event": "stop"})).json()["result"]
    assert why["state"] == "off" and why["events"][0]["event"] == "stop"
    log = (await http.get("/log")).json()["result"]
    assert [(e["source"], e["event"], e["state"]) for e in log] == [
        ("off", "start", "on"),
        ("on", "stop", "off"),
    ]


@pytest.mark.parametrize(
    ("method", "path", "body", "status", "error"),
    [
        ("GET", "/machines/D::ovne", None, 404, "UnknownMachine"),
        ("GET", OVEN + "/params/nope", None, 404, "UnknownParameter"),
        ("POST", "/machines/D::ovne/events/start", None, 404, "UnknownMachine"),
        ("POST", OVEN + "/events/stop", None, 409, "TransitionNotAllowed"),
        ("POST", OVEN + "/events/start", None, 422, "ArgumentRejected"),
        ("POST", OVEN + "/events/start", [1], 400, "ValueError"),
        ("PUT", OVEN + "/params/power", {"value": 1000}, 422, "SettingRejected"),
        ("PUT", OVEN + "/params/power", {}, 400, "ValueError"),
        ("POST", OVEN + "/control/force_state", {"state": "on"}, 403, "PermissionError"),
        ("POST", OVEN + "/control/dance", None, 400, "ValueError"),
    ],
)
async def test_http_errors(
    http: httpx.AsyncClient,
    ui: UIServers,
    method: str,
    path: str,
    body: Any,
    status: int,
    error: str,
) -> None:
    r = await http.request(method, path, json=body)
    assert (r.status_code, r.json()["error_type"]) == (status, error)
    assert not r.json()["error"].startswith("'unknown")  # not the repr of a KeyError
    assert ui.bridge.names() == ["D::oven"]  # a typo is not tracked as a machine


async def test_http_failed_callback(http: httpx.AsyncClient) -> None:
    await http.post(OVEN + "/events/start", json={"minutes": 1})
    r = await http.post(OVEN + "/events/fail")
    assert r.status_code == 500 and "no heat" in r.json()["error"]


async def test_http_ownership(http: httpx.AsyncClient) -> None:
    alice, bob = {"X-FSM-User": "alice"}, {"X-FSM-User": "bob"}
    assert (await http.put(OVEN + "/owner", headers=alice)).json() == {"result": "alice"}
    power = OVEN + "/params/power"
    r = await http.put(power, json={"value": 1}, headers=bob)
    assert r.status_code == 403 and r.json()["error_type"] == "NotOwner"
    assert (await http.put(power, json={"value": 1}, headers=alice)).status_code == 200
    assert (await http.delete(OVEN + "/owner", headers=bob)).status_code == 403
    assert (await http.delete(OVEN + "/owner", headers=alice)).status_code == 200


async def test_an_allowed_origin_can_use_http(http: httpx.AsyncClient) -> None:
    """A web app served elsewhere: the browser asks first, then lets the page read."""
    path = OVEN + "/params/power"
    ask = {"Access-Control-Request-Method": "PUT", "Access-Control-Request-Headers": "x-fsm-user"}
    r = await http.options(path, headers={"Origin": APP, **ask})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == APP
    r = await http.put(path, json={"value": 1}, headers={"Origin": APP})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == APP
    # any other site: neither asked, nor read, nor obeyed
    evil = {"Origin": "http://evil.example"}
    assert (await http.options(path, headers={**evil, **ask})).status_code == 400
    assert "access-control-allow-origin" not in (await http.get(OVEN, headers=evil)).headers
    r = await http.put(path, json={"value": 99}, headers=evil)
    assert r.status_code == 403
    assert (await http.get(path)).json()["value"] == 1.0


async def test_http_commands_of_the_local_view_need_its_token(ui: UIServers) -> None:
    async with httpx.AsyncClient(base_url=base(ui, local=True) + "/api/v1") as http:
        assert (await http.get(base(ui, local=True) + "/api/v1")).json()["local"] is True
        r = await http.post(OVEN + "/control/force_state", json={"state": "on"})
        assert r.status_code == 403


async def test_only_changed_params_are_sent(ui: UIServers) -> None:
    ws = await WS.open(ui)
    try:
        await ws.call("watch", machines=["D::oven"])
        first = await ws.recv(lambda m: m["type"] == "machine")
        assert set(first["params"]) == {"power", "label", "profile"}
        assert (await ws.call("set", machine="D::oven", param="power", value=9))["ok"]
        m = await ws.recv(lambda m: m["type"] == "params")
        assert {n: p["value"] for n, p in m["params"].items()} == {"power": 9.0}
        await ws.call("unwatch", machines=["D::oven"])
        ws.inbox.clear()
        await ws.call("set", machine="D::oven", param="power", value=8)
        await ws.call("machines")
        assert not [m for m in ws.inbox if m["type"] == "params"]
    finally:
        await ws.close()


async def test_large_values_are_fetched_separately(ui: UIServers, http: httpx.AsyncClient) -> None:
    assert ui.bridge.runtime is not None
    machine = ui.bridge.runtime.machine("D::oven")
    values = [float(i) for i in range(20000)]
    machine.profile = values
    remote = ui.bridge.directory.get("D::oven")
    await eventually(lambda: "profile" in remote.params and remote.params["profile"].size > 65536)
    shown = (await http.get(OVEN)).json()["params"]["profile"]
    assert shown["value"] is None and shown["size"] > 65536
    whole = (await http.get(OVEN + "/params/profile")).json()
    assert whole["value"] == values and "size" not in whole


async def test_malformed_messages_do_not_end_the_connection(ui: UIServers) -> None:
    ws = await WS.open(ui)
    try:
        for raw in ("not json", "[1]"):
            await ws.conn.send(raw)
            reply = await ws.recv(lambda m: m["type"] == "reply")
            assert reply["id"] is None and not reply["ok"]
        for op, fields in [("dance", {}), ("watch", {"machines": "D::oven"}), ("send", {})]:
            reply = await ws.call(op, **fields)
            assert not reply["ok"] and reply["error_type"] == "ValueError"
        assert (await ws.call("machines"))["result"] == ["D::oven"]
    finally:
        await ws.close()


async def test_watching_everything_includes_later_machines(ui: UIServers, bus: MemoryBus) -> None:
    ws = await WS.open(ui)
    other = DomainRuntime(bus.transport(), [Late], hb_interval=0.1)
    try:
        await ws.call("watch", machines="*")
        await other.start()
        m = await ws.recv(lambda m: m.get("machine") == "E::late" and m.get("state") == "idle")
        assert m["type"] == "machine" and "meta" in m
    finally:
        await ws.close()
        await other.stop()


# -- the same from Python ------------------------------------------------------------------------


async def test_tree_watch(bus: MemoryBus) -> None:
    seen: list[Change] = []
    first = DomainRuntime(bus.transport(), [Oven], hb_interval=0.1)
    second = DomainRuntime(bus.transport(), [Late], hb_interval=0.1)
    await first.start()
    tree = Tree(bus.transport(), hb_interval=0.1)
    await tree.start()

    async def follow() -> None:
        async for change in tree.watch("[DE]::*"):
            seen.append(change)

    def has(**want: Any) -> bool:
        return any(all(getattr(c, k) == v for k, v in want.items()) for c in seen)

    task = asyncio.create_task(follow())
    try:
        await eventually(lambda: has(machine="D::oven", kind="snapshot", state="off"))
        await second.start()
        await eventually(lambda: has(machine="E::late", kind="snapshot", state="idle"))
        late = await tree.get("E::late")
        await late.send("go")
        await eventually(lambda: has(machine="E::late", kind="state", event="go", state="busy"))
        oven = await tree.get("D::oven")
        await oven.params["power"].set(3)
        await eventually(lambda: any(c.kind == "params" for c in seen))
        [c] = [c for c in seen if c.kind == "params"]
        assert {n: p.value for n, p in c.params.items()} == {"power": 3.0}
        await second.stop(graceful=False)
        await eventually(lambda: has(machine="E::late", kind="dead"))
    finally:
        await tree.close()
        await asyncio.wait_for(task, 2)  # closing the tree ends the loop
        await first.stop()
    assert not tree.directory._listeners and not tree.directory._name_listeners


async def test_tree_watch_of_a_machine_that_is_not_running(bus: MemoryBus) -> None:
    async with Tree(bus.transport(), hb_interval=0.1) as tree:
        async for change in tree.watch("X::nobody"):
            assert (change.machine, change.kind) == ("X::nobody", "dead")
            break
