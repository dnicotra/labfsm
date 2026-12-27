"""Why a machine does what it does: the reports behind ``labfsm why`` and
``MachineHandle.why()``, and the check of the names its conditions use (decision D26)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

from ._compat import enabled_event_ids, transition_guards
from .messages import EventReport, Finding, RuleReport, TransitionReport, WhyReply
from .rules import Predicate, negated

if TYPE_CHECKING:
    from .machine import DistributedStateMachine
    from .runtime import MachineHost

__all__ = ["explain", "format_why", "name_problems"]


def _transitions(cls: type[DistributedStateMachine]) -> Iterator[tuple[Any, list[str]]]:
    for state in cls.states_map.values():
        for tr in state.transitions:
            yield tr, [str(e) for e in tr.events]


def name_problems(machine: DistributedStateMachine) -> list[str]:
    """The states and parameters that the machine's rules and predicate guards name and that
    the related machines, by the descriptions they published, do not have.

    Args:
        machine: A hosted machine.
    """
    cls = type(machine)
    conditions: list[tuple[str, Predicate]] = [(r.event, r.predicate) for r in cls.fsm_rules]
    for tr, events in _transitions(cls):
        for _, guard, _ in transition_guards(tr):
            if isinstance(guard, Predicate):
                conditions.append((", ".join(events), guard))
    found: dict[str, None] = {}
    for event, predicate in conditions:
        for used in predicate.related_names():
            problem = used.problem(machine)
            if problem is not None:
                found[f"{event} uses {used.text}, but {problem}"] = None
    return list(found)


async def explain(host: MachineHost, event: str | None) -> WhyReply:
    """Answer a :class:`~labfsm.messages.WhyRequest`.

    Args:
        host: The host of the machine asked about.
        event: Event name (``None``: every event that a rule fires).
    """
    assert host.machine is not None
    cls = host.cls
    reply = WhyReply(machine=host.name, state=host.state)
    known = list(dict.fromkeys(e for _, events in _transitions(cls) for e in events))
    if event is None:
        events = list(dict.fromkeys(r.event for r in cls.fsm_rules))
    elif event in known:
        events = [event]
    else:
        reply.error = f"{host.name} has no event {event!r} (events: {', '.join(known)})"
        return reply
    enabled = await enabled_event_ids(host.machine)
    reply.state = host.state
    reply.events = [_explain_event(host, e, e in enabled) for e in events]
    return reply


def _explain_event(host: MachineHost, event: str, passes: bool) -> EventReport:
    """``passes``: an active transition of the event exists and its guards let it through."""
    machine = host.machine
    current = host.active_for_rules()
    rules = [
        RuleReport(
            sources=sorted(rule.sources),
            active=bool(rule.sources & current),
            condition=_root(rule.predicate, machine),
        )
        for rule in host.rules.rules
        if rule.event == event
    ]
    transitions = [
        TransitionReport(
            source=tr.source.id,
            target=", ".join(t.id for t in tr.targets),
            active=tr.source.id in current,
            guards=[_guard(*g, machine) for g in transition_guards(tr)],
        )
        for tr, events in _transitions(host.cls)
        if event in events
    ]
    enabled, verdict = _verdict(host, event, rules, transitions, passes)
    return EventReport(
        event=event,
        automatic=bool(rules),
        enabled=enabled,
        verdict=verdict,
        rules=rules,
        transitions=transitions,
    )


def _root(predicate: Predicate, machine: Any) -> Finding:
    """The finding of a whole condition. Where a part raises, its value is what the rule
    engine makes of it: the condition does not hold."""
    found = predicate.explain(machine)
    try:
        found.value = predicate.evaluate(machine)
    except Exception:
        found.value = None
    return found


def _guard(text: str, guard: Any, expected: bool, machine: Any) -> Finding:
    if not isinstance(guard, Predicate):
        return Finding(text=text, detail="a function of the machine, not looked into")
    found = _root(guard, machine)
    return found if expected else negated(found, text)


def _verdict(
    host: MachineHost,
    event: str,
    rules: list[RuleReport],
    transitions: list[TransitionReport],
    passes: bool,
) -> tuple[bool, str]:
    if not any(t.active for t in transitions):
        sources = ", ".join(dict.fromkeys(t.source for t in transitions))
        return False, f"cannot happen in state {host.state}, only in {sources}"
    here = [r.condition.value for r in rules if r.active]
    if not here:  # sent by hand from this state
        return passes, "can be sent now" if passes else "refused if sent now, by a guard"
    if host.rules_halted:
        return False, (
            "does not fire: the rules looped (RuleLoopError), automatic transitions are "
            "halted until the next command"
        )
    if True not in here:
        how = "unknown" if None in here else "false"
        return False, f"does not fire: its condition is {how}"
    if not passes:
        return False, "does not fire: its condition holds, but a guard refuses it"
    failure = host.rule_failures.get(event)
    if failure is not None:
        return False, f"its condition holds, but the transition failed: {failure}"
    if host.running is not None:
        return True, f"its condition holds; the machine is running {host.running}"
    return True, "its condition holds: it fires now"


# -- text ---------------------------------------------------------------------------------

_VALUES = {True: "true", False: "false", None: "unknown"}
_OPS = {"any": "any of", "all": "all of", "not": "not"}


def _lines(found: Finding, indent: int) -> Iterator[str]:
    head = f"{' ' * indent}{_VALUES[found.value]:<8} "
    if found.op is not None:
        yield head + _OPS[found.op]
        for part in found.parts:
            yield from _lines(part, indent + 2)
    else:
        yield head + found.text + (f"  ({found.detail})" if found.detail else "")


def format_why(reply: WhyReply) -> str:
    """A report as text, as ``labfsm why`` prints it.

    Args:
        reply: The report.
    """
    out = [f"{reply.machine}  {reply.state}"]
    for ev in reply.events:
        out.append(f"{ev.event}{' (automatic)' if ev.automatic else ''}: {ev.verdict}")
        rules = [r for r in ev.rules if r.active] or ev.rules
        for rule in rules:
            out.append(f"  rule in {', '.join(rule.sources)}:")
            out += _lines(rule.condition, 4)
        transitions = [t for t in ev.transitions if t.active] or ev.transitions
        for tr in transitions:
            if tr.guards:
                out.append(f"  guards of {tr.source} -> {tr.target}:")
                for guard in tr.guards:
                    out += _lines(guard, 4)
    if not reply.events:
        out.append("no automatic transitions: name an event to see why it is refused")
    return "\n".join(out)
