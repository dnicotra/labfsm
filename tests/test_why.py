"""``labfsm why`` and the check of the names that rules and guards use."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest
from statemachine import State

from labfsm import (
    Child,
    Children,
    CommandInterrupted,
    CommandRejected,
    DistributedStateMachine,
    MachineDead,
    Monitored,
    Peer,
    Setting,
    Tree,
    instance,
    predicate,
)
from labfsm.explain import format_why
from labfsm.messages import EventReport, Finding
from labfsm.testing import TreeFactory

from .helpers import eventually


class Psu(DistributedStateMachine, domain="W", name="psu"):
    off = State(initial=True)
    on = State()
    fault = State()

    switch_on = off.to(on)
    break_ = off.to(fault) | on.to(fault)
    reset = fault.to(off)

    current = Setting(float, unit="A", default=0.5)


def coordinator(condition: Any = None, *, guard: Any = None) -> type[DistributedStateMachine]:
    """A parent of ``W::psu`` with the rule ``trip`` on ``condition`` and the guard
    ``guard`` on ``start``."""

    class Lab(DistributedStateMachine, domain="W", name="lab"):
        idle = State(initial=True)
        running = State()
        error = State()

        psu = Child("W::psu")
        start = idle.to(running, cond=guard(psu)) if guard else idle.to(running)
        stop = running.to(idle)
        recover = error.to(idle)
        trip = running.to(error)
        if condition:
            trip = trip.when(condition(psu))

    return Lab


async def report(tree: Tree, event: str, name: str = "W::lab") -> EventReport:
    [found] = (await (await tree.get(name)).why(event)).events
    return found


def errors(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]


# -- names ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("condition", "message"),
    [
        (
            lambda psu: psu.is_("falt"),
            "trip uses psu.is_('falt'), but W::psu has no state 'falt': did you mean 'fault'?",
        ),
        (
            lambda psu: psu.is_dead() | ~(psu.is_("on") & psu.is_("xyz")),
            "trip uses psu.is_('xyz'), but W::psu has no state 'xyz': it has off, on, fault",
        ),
        (
            lambda psu: psu.params.curent.above(2),
            "trip uses psu.params.curent.above(2), but W::psu has no parameter 'curent': "
            "did you mean 'current'?",
        ),
    ],
    ids=["state", "nested", "parameter"],
)
async def test_a_rule_naming_what_does_not_exist_is_an_error(
    condition: Any, message: str, tree_factory: TreeFactory, caplog: pytest.LogCaptureFixture
) -> None:
    tree = await tree_factory(coordinator(condition), Psu, hb_interval=0.1)
    host = tree.host("W::lab")
    await eventually(lambda: host.name_problems == [message])
    assert sum(message in e for e in errors(caplog)) == 1
    assert any(message in r.message for r in host.local_log)


async def test_a_guard_naming_what_does_not_exist_is_an_error(tree_factory: TreeFactory) -> None:
    tree = await tree_factory(coordinator(guard=lambda psu: psu.is_("onn")), Psu)
    host = tree.host("W::lab")
    await eventually(lambda: len(host.name_problems) == 1)
    assert host.name_problems[0].startswith("start uses psu.is_('onn'), but W::psu has no")


async def test_right_names_are_not_reported(
    tree_factory: TreeFactory, caplog: pytest.LogCaptureFixture
) -> None:
    class Nested(DistributedStateMachine, domain="W", name="nested"):
        class outer(State.Compound):
            inner = State(initial=True)
            other = State()
            go = inner.to(other)

        end = State()
        finish = outer.to(end)
        back = end.to(outer)

    class Watcher(DistributedStateMachine, domain="W", name="watcher"):
        ok = State(initial=True)
        bad = State()
        psu = Peer("W::psu")
        nested = Peer("W::nested")
        gone = Peer("ELSEWHERE::gone")
        alarm = ok.to(bad).when(
            psu.is_("DEAD", "UNKNOWN", "fault")
            | nested.is_("other", "end")
            | psu.params.current.above(2)
            | gone.is_("whatever")
        )
        back = bad.to(ok)

    tree = await tree_factory(Watcher, Psu, Nested, hb_interval=0.1)
    watcher: Any = tree.machine("W::watcher")
    await eventually(lambda: watcher.nested.is_("inner") and watcher.gone.is_dead())
    assert watcher.psu.is_("off") and watcher.nested.is_("outer", "end", "UNKNOWN")
    assert tree.host("W::watcher").name_problems == [] and errors(caplog) == []


async def test_a_group_may_mix_classes(
    tree_factory: TreeFactory, caplog: pytest.LogCaptureFixture
) -> None:
    class Valve(DistributedStateMachine, domain="W", name="valve"):
        closed = State(initial=True)
        opened = State()
        toggle = closed.to(opened) | opened.to(closed)

    class Group(DistributedStateMachine, domain="W", name="group"):
        ok = State(initial=True)
        bad = State()
        both = Children("W::{psu,valve}")
        alarm = ok.to(bad).when(both.any("fault") | (both.count("opend") >= 1))
        back = bad.to(ok)

    tree = await tree_factory(Group, Valve, Psu)
    host = tree.host("W::group")
    await eventually(lambda: bool(host.name_problems))
    assert host.name_problems == [
        "alarm uses both.count('opend') >= 1, but no machine of both has a state 'opend': "
        "did you mean 'opened'?"
    ]
    group: Any = tree.machine("W::group")
    assert not group.both.any("fault") and group.both.count("closed") == 1
    assert len(errors(caplog)) == 1


async def test_asking_for_a_wrong_state_in_code_is_logged_once(
    tree_factory: TreeFactory, caplog: pytest.LogCaptureFixture
) -> None:
    tree = await tree_factory(coordinator(), Psu)
    lab: Any = tree.machine("W::lab")
    await eventually(lambda: lab.psu.is_("off"))
    for _ in range(3):
        assert not lab.psu.is_("of")
    assert errors(caplog) == [
        "asked for a state that does not exist: W::psu has no state 'of': did you mean 'off'?"
    ]
    psu = await tree.get("W::psu")
    with pytest.raises(TimeoutError):
        await psu.wait_for("onn", timeout=0.05)
    assert "'onn'" in errors(caplog)[-1]


async def test_a_restarted_machine_is_described_anew(
    tree_factory: TreeFactory, caplog: pytest.LogCaptureFixture
) -> None:
    """Its process may run another version of the class."""

    class Before(DistributedStateMachine, domain="DEV", name="dev"):
        old = State(initial=True)
        other = State()
        go = old.to(other) | other.to(old)

    class After(DistributedStateMachine, domain="DEV", name="dev"):
        new = State(initial=True)
        other = State()
        go = new.to(other) | other.to(new)

    class Watcher(DistributedStateMachine, domain="W", name="watcher"):
        ok = State(initial=True)
        bad = State()
        dev = Peer("DEV::dev")
        alarm = ok.to(bad).when(dev.is_("new"))
        back = bad.to(ok)

    tree = await tree_factory(Watcher, Before, hb_interval=0.1)
    host = tree.host("W::watcher")
    await eventually(lambda: "no state 'new'" in "".join(host.name_problems))
    await tree.kill("DEV")
    watcher: Any = tree.machine("W::watcher")
    await eventually(lambda: watcher.dev.is_dead())
    assert len(host.name_problems) == 1 and len(errors(caplog)) == 1  # not logged again
    tree.specs["DEV"] = [instance(After)]
    await tree.revive("DEV")
    await (await tree.get("W::watcher")).wait_for("bad")
    assert host.name_problems == []


# -- why ------------------------------------------------------------------------------------


async def test_why_explains_each_part_of_a_condition(tree_factory: TreeFactory) -> None:
    Lab = coordinator(lambda psu: psu.is_("fault") | psu.is_dead() | psu.params.current.above(2))
    tree = await tree_factory(Lab, Psu)
    lab = await tree.get("W::lab")
    await tree.settle()

    r = await report(tree, "trip")
    assert not r.enabled and r.verdict == "cannot happen in state idle, only in running"
    await lab.send("start")
    r = await report(tree, "trip")
    assert r.automatic and not r.enabled
    assert r.verdict == "does not fire: its condition is false"
    [rule] = r.rules
    assert rule.active and rule.sources == ["running"] and rule.condition.op == "any"
    assert [(p.text, p.value, p.detail) for p in rule.condition.parts] == [
        ("psu.is_('fault')", False, "W::psu is off"),
        ("psu.is_dead()", False, "W::psu is off"),
        ("psu.params.current.above(2)", False, "W::psu.current = 0.5 A"),
    ]
    assert format_why(await lab.why()).splitlines() == [
        "W::lab  running",
        "trip (automatic): does not fire: its condition is false",
        "  rule in running:",
        "    false    any of",
        "      false    psu.is_('fault')  (W::psu is off)",
        "      false    psu.is_dead()  (W::psu is off)",
        "      false    psu.params.current.above(2)  (W::psu.current = 0.5 A)",
    ]
    await tree.exclude("W::lab", "W::psu")
    parts = (await report(tree, "trip")).rules[0].condition.parts
    assert {p.detail for p in parts} == {"W::psu is excluded"}


async def test_why_shows_a_wrong_name(tree_factory: TreeFactory) -> None:
    tree = await tree_factory(coordinator(lambda psu: ~psu.is_("onn")), Psu)
    await tree.settle()
    condition = (await report(tree, "trip")).rules[0].condition
    assert (condition.text, condition.value) == ("~psu.is_('onn')", True)
    assert condition.detail == "W::psu is off; W::psu has no state 'onn': did you mean 'on'?"


async def test_why_of_own_readings_and_functions(tree_factory: TreeFactory) -> None:
    class Oven(DistributedStateMachine, domain="W", name="oven"):
        on = State(initial=True)
        hot = State()
        temp = Monitored(float, unit="°C", every=0.02)
        flow = Monitored(float, every=None)
        cool = Monitored(float, every=0.02, polled_in=["hot"])
        broken = False

        too_hot = predicate(lambda m: m.temp > 90, "too hot", uses=["temp"])
        buggy = predicate(lambda m: 1 / 0 > 1, "buggy")
        trip = on.to(hot).when(temp.above(90) | (flow.below(1) & ~too_hot) | cool.above(1))
        bug = on.to(hot).when(buggy | temp.above(-300))
        back = hot.to(on)

        def read_temp(self) -> float:
            if self.broken:
                raise OSError("no reply")
            return 21.5

        def read_cool(self) -> float:
            return 0.0

    tree = await tree_factory(Oven)
    oven: Any = tree.machine("W::oven")
    await eventually(lambda: oven.temp is not None)

    def flat(f: Finding) -> list[tuple[str, bool | None, str]]:
        return [x for p in f.parts for x in flat(p)] or [(f.text, f.value, f.detail)]

    r = await report(tree, "trip", "W::oven")
    assert r.verdict == "does not fire: its condition is unknown"
    assert flat(r.rules[0].condition) == [
        ("temp.above(90)", False, "temp = 21.5 °C"),
        ("flow.below(1)", None, "flow has no value yet"),
        ("~too hot", True, "temp = 21.5 °C"),
        ("cool.above(1)", None, "cool is not polled in this state"),
    ]
    # a condition that raises never fires, even if another part holds: as the engine does
    r = await report(tree, "bug", "W::oven")
    assert not r.enabled and r.rules[0].condition.value is None
    assert flat(r.rules[0].condition)[0][2] == "raised ZeroDivisionError: division by zero"

    oven.broken = True
    await eventually(lambda: oven.fsm_params["temp"]._read(oven)[1] == "error")
    r = await report(tree, "trip", "W::oven")
    assert "temp cannot be read" in flat(r.rules[0].condition)[0][2]
    assert "no reply" in flat(r.rules[0].condition)[0][2]


async def test_why_of_a_group(tree_factory: TreeFactory) -> None:
    class Crate(DistributedStateMachine, domain="W", name="crate"):
        ok = State(initial=True)
        bad = State()
        few = Children("W::p{0..2}")
        many = Children("W::p{0..5}")
        alarm = ok.to(bad).when(few.any("fault") & (many.count("on", "off") >= 7))
        back = bad.to(ok)

    tree = await tree_factory(Crate, *(instance(Psu, name=f"p{i}") for i in range(6)))
    await (await tree.get("W::p1")).send("switch_on")
    await tree.exclude("W::crate", "W::p2")
    await tree.settle()
    parts = (await report(tree, "alarm", "W::crate")).rules[0].condition.parts
    assert [(p.text, p.detail) for p in parts] == [
        ("few.any('fault')", "off: W::p0; on: W::p1; excluded: W::p2"),
        (
            "many.count('on', 'off') >= 7",
            "off: W::p0, W::p3, W::p4, W::p5; on: W::p1; excluded: W::p2",
        ),
    ]


async def test_why_an_event_is_refused(tree_factory: TreeFactory) -> None:
    class Gate(DistributedStateMachine, domain="W", name="gate"):
        shut = State(initial=True)
        open_ = State()
        psu = Peer("W::psu")
        ready = False
        enter = shut.to(open_, cond=[psu.is_("on"), "is_ready"], unless=psu.is_("fault"))
        leave = open_.to(shut)

        def is_ready(self) -> bool:
            return self.ready

    tree = await tree_factory(Gate, Psu)
    await tree.settle()
    r = await report(tree, "enter", "W::gate")
    assert not r.automatic and not r.enabled
    assert r.verdict == "refused if sent now, by a guard"
    assert [(g.text, g.value) for g in r.transitions[0].guards] == [
        ("psu.is_('on')", False),
        ("is_ready", None),
        ("~psu.is_('fault')", True),
    ]
    assert "  guards of shut -> open_:" in format_why(
        await (await tree.get("W::gate")).why("enter")
    )
    tree.machine("W::gate").ready = True  # type: ignore[attr-defined]
    await (await tree.get("W::psu")).send("switch_on")
    await tree.settle()
    r = await report(tree, "enter", "W::gate")
    assert r.enabled and r.verdict == "can be sent now"


async def test_why_a_rule_that_holds_does_not_fire(tree_factory: TreeFactory) -> None:
    class Stuck(DistributedStateMachine, domain="W", name="stuck"):
        a = State(initial=True)
        b = State()
        x = Setting(float, default=0.0)
        guarded = a.to(b, cond="never").when(x.above(0))
        fails = a.to(b).when(x.above(1))
        back = b.to(a)
        never = False

        def before_fails(self) -> None:
            raise RuntimeError("valve stuck")

    tree = await tree_factory(Stuck)
    stuck = await tree.get("W::stuck")
    await stuck.params.x.set(2.0)
    await tree.settle()
    r = await report(tree, "guarded", "W::stuck")
    assert r.verdict == "does not fire: its condition holds, but a guard refuses it"
    r = await report(tree, "fails", "W::stuck")
    assert not r.enabled
    assert r.verdict == (
        "its condition holds, but the transition failed: RuntimeError: valve stuck"
    )


async def test_why_after_a_rule_loop(tree_factory: TreeFactory) -> None:
    class Loop(DistributedStateMachine, domain="W", name="loop"):
        a = State(initial=True)
        b = State()
        x = Setting(float, default=0.0)
        go = a.to(b).when(x.above(0))
        back = b.to(a).when(x.above(0))

    tree = await tree_factory(Loop)
    loop = await tree.get("W::loop")
    await loop.params.x.set(1.0)
    await eventually(lambda: tree.host("W::loop").rules_halted)
    verdicts = [e.verdict for e in (await loop.why()).events]
    assert sum("halted until the next command" in v for v in verdicts) == 1


async def test_why_answers_while_a_command_runs(tree_factory: TreeFactory) -> None:
    class Slow(DistributedStateMachine, domain="W", name="slow"):
        a = State(initial=True)
        b = State()
        x = Setting(float, default=1.0, immediate=True)
        go = a.to(b)
        done = b.to(a).when(x.above(0), interrupt=False)

        async def after_go(self) -> None:
            await asyncio.sleep(30)

    tree = await tree_factory(Slow)
    slow = await tree.get("W::slow")
    task = asyncio.create_task(slow.send("go", timeout=60))
    await slow.wait_for("b")
    async with asyncio.timeout(2):
        r = await report(tree, "done", "W::slow")
    assert r.enabled and "running event 'go'" in r.verdict
    await slow.abort()
    with pytest.raises(CommandInterrupted):
        await task


async def test_why_errors(tree_factory: TreeFactory) -> None:
    tree = await tree_factory(coordinator(), Psu, hb_interval=0.1)
    lab = await tree.get("W::lab")
    with pytest.raises(CommandRejected, match=r"W::lab has no event 'nope' \(events: start, "):
        await lab.why("nope")
    assert "no automatic transitions" in format_why(await lab.why())
    await tree.kill("W")
    with pytest.raises(MachineDead):
        await lab.why()
