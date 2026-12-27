"""Predicates and the ``.when()`` rule engine.

A :class:`Predicate` is built at class-definition time from relationship and parameter
descriptors (``psu.is_("fault")``, ``current.above(2.0)``, ``chans.any("tripped")``) and
evaluated against a machine *instance*. Predicates compose with ``|``, ``&`` and ``~`` and
work both as ``cond=`` guards and in ``.when(...)``.

Evaluation never fires on stale information: a relationship whose state is ``UNKNOWN``
matches no state, and a parameter whose quality is not ``"ok"`` satisfies no comparison.
"""

from __future__ import annotations

import difflib
import logging
import operator
from collections.abc import Awaitable, Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from ._compat import FunctionLike
from .errors import RuleLoopError
from .messages import Finding

if TYPE_CHECKING:
    from .params import Param
    from .proxies import Relationship

__all__ = [
    "MAX_AUTOMATIC_TRANSITIONS",
    "ParamPredicates",
    "Predicate",
    "Rule",
    "RuleEngine",
]

log = logging.getLogger("labfsm.rules")

MAX_AUTOMATIC_TRANSITIONS = 32
"""Loop guard: automatic transitions allowed per external trigger."""


Truth = bool | None
"""Three-valued truth: ``None`` means *unknown* (stale or missing information)."""


class Predicate(FunctionLike):
    """Condition over a machine instance, in three-valued (Kleene) logic.

    :meth:`evaluate` returns ``True``, ``False`` or ``None`` (unknown: the information it
    needs is stale — a relationship ``UNKNOWN``, a parameter with quality ``stale``,
    ``error`` or ``inactive``). ``|``, ``&`` and ``~`` follow Kleene logic, so ``~p`` is
    unknown when ``p`` is. Rules fire, and guards pass, only on a definite ``True``.
    """

    def __init__(self) -> None:
        """Make the predicate usable as a python-statemachine condition (``cond=``)."""
        self._init_function_like("pred")

    def evaluate(self, machine: Any) -> Truth:
        """Return ``True``, ``False`` or ``None`` (unknown) for ``machine``.

        Args:
            machine: The machine to evaluate on.
        """
        raise NotImplementedError

    def __call__(self, machine: Any) -> bool:
        """Whether the predicate is definitely ``True`` for ``machine`` (unknown is ``False``).

        Args:
            machine: The machine to evaluate on.
        """
        return self.evaluate(machine) is True

    def __or__(self, other: Predicate) -> Predicate:
        """``p | q``: Kleene OR (true if either is true, unknown if neither is but one is unknown).

        Args:
            other: The other predicate.
        """
        return _Any([self, _as_predicate(other)])

    def __and__(self, other: Predicate) -> Predicate:
        """``p & q``: Kleene AND (false if either is false, unknown if neither is but one is
        unknown).

        Args:
            other: The other predicate.
        """
        return _All([self, _as_predicate(other)])

    def __invert__(self) -> Predicate:
        """``~p``: Kleene NOT (unknown stays unknown)."""
        return _Not(self)

    def __bool__(self) -> bool:
        """Always raise: ``or``, ``and`` and ``not`` would not build a predicate.

        Raises:
            TypeError: always; combine predicates with ``|``, ``&`` and ``~``.
        """
        raise TypeError(
            "A predicate has no truth value at class level; combine predicates with "
            "| & ~ (not 'or', 'and', 'not')"
        )

    def describe(self) -> str:
        """Human-readable form, used in logs."""
        return type(self).__name__

    def detail(self, machine: Any) -> str:
        """What decides the predicate's value on ``machine`` now, in words (``""``: nothing
        to add to :meth:`describe`).

        Args:
            machine: The machine to look at.
        """
        return ""

    def explain(self, machine: Any) -> Finding:
        """The predicate's value on ``machine`` and the reason, part by part.

        Args:
            machine: The machine to evaluate on.
        """
        try:
            return Finding(
                text=self.describe(), value=self.evaluate(machine), detail=self.detail(machine)
            )
        except Exception as err:
            return Finding(text=self.describe(), detail=f"raised {type(err).__name__}: {err}")

    def related_names(self) -> Iterator[RelatedName]:
        """The names of other machines' states and parameters that the predicate relies on."""
        return iter(())


def kleene_or(values: Iterable[Truth]) -> Truth:
    """True if any is True, else unknown if any is unknown, else False.

    Args:
        values: Three-valued truths.
    """
    unknown = False
    for v in values:
        if v is True:
            return True
        if v is None:
            unknown = True
    return None if unknown else False


def kleene_and(values: Iterable[Truth]) -> Truth:
    """False if any is False, else unknown if any is unknown, else True.

    Args:
        values: Three-valued truths.
    """
    unknown = False
    for v in values:
        if v is False:
            return False
        if v is None:
            unknown = True
    return None if unknown else True


def kleene_not(value: Truth) -> Truth:
    """Negation; unknown stays unknown.

    Args:
        value: A three-valued truth.
    """
    return None if value is None else not value


def _as_predicate(value: Any) -> Predicate:
    if not isinstance(value, Predicate):
        raise TypeError(f"expected a predicate, got {value!r}")
    return value


class _Joined(Predicate):
    """``p | q`` or ``p & q``."""

    op: Literal["any", "all"]

    def __init__(self, parts: Sequence[Predicate]) -> None:
        super().__init__()
        self.parts = list(parts)

    def explain(self, machine: Any) -> Finding:
        findings: list[Finding] = []
        for p in self.parts:
            found = p.explain(machine)
            findings += found.parts if found.op == self.op else [found]  # (a | b) | c
        join = kleene_or if self.op == "any" else kleene_and
        return Finding(
            text=self.describe(), value=join(f.value for f in findings), op=self.op, parts=findings
        )

    def related_names(self) -> Iterator[RelatedName]:
        for p in self.parts:
            yield from p.related_names()


class _Any(_Joined):
    op = "any"

    def evaluate(self, machine: Any) -> Truth:
        return kleene_or(p.evaluate(machine) for p in self.parts)

    def describe(self) -> str:
        return "(" + " | ".join(p.describe() for p in self.parts) + ")"


class _All(_Joined):
    op = "all"

    def evaluate(self, machine: Any) -> Truth:
        return kleene_and(p.evaluate(machine) for p in self.parts)

    def describe(self) -> str:
        return "(" + " & ".join(p.describe() for p in self.parts) + ")"


class _Not(Predicate):
    def __init__(self, inner: Predicate) -> None:
        super().__init__()
        self.inner = inner

    def evaluate(self, machine: Any) -> Truth:
        return kleene_not(self.inner.evaluate(machine))

    def describe(self) -> str:
        return f"~{self.inner.describe()}"

    def explain(self, machine: Any) -> Finding:
        return negated(self.inner.explain(machine), self.describe())

    def related_names(self) -> Iterator[RelatedName]:
        return self.inner.related_names()


def negated(found: Finding, text: str) -> Finding:
    """The finding of a condition's negation.

    Args:
        found: The finding of the condition itself.
        text: The negation as written.
    """
    value = kleene_not(found.value)
    if found.op is None:
        return Finding(text=text, value=value, detail=found.detail)
    return Finding(text=text, value=value, op="not", parts=[found])


class Lambda(Predicate):
    """Wrap ``fn(machine) -> bool | None`` as a predicate (escape hatch).

    ``uses`` names the machine's own parameters the function reads: if any of them is not
    of quality ``ok`` the predicate is unknown and ``fn`` is not called.
    """

    def __init__(
        self,
        fn: Callable[[Any], Truth],
        label: str | Callable[[], str] | None = None,
        uses: Sequence[str] = (),
    ) -> None:
        """
        Args:
            fn: Called with the machine; returns ``True``, ``False`` or ``None`` (unknown).
            label: Text used by :meth:`describe`, or a callable returning it (default: the
                function's name).
            uses: Names of the machine's own parameters ``fn`` reads.
        """
        super().__init__()
        self.fn = fn
        self.label = label or getattr(fn, "__name__", "lambda")
        self.uses = tuple(uses)

    def evaluate(self, machine: Any) -> Truth:
        """Unknown if a parameter in ``uses`` is not ``ok``; otherwise ``fn(machine)``.

        Args:
            machine: The machine to evaluate on.
        """
        if self.uses:
            from .params import param_state

            for name in self.uses:
                st = param_state(machine, name)
                if st.quality != "ok" or st.value is None:
                    return None
        result = self.fn(machine)
        return None if result is None else bool(result)

    def describe(self) -> str:
        """The label."""
        return self.label() if callable(self.label) else str(self.label)

    def detail(self, machine: Any) -> str:
        """The parameters in ``uses`` and their values.

        Args:
            machine: The machine to look at.
        """
        return ", ".join(own_param_detail(machine, name) for name in self.uses)


# -- relationship predicates --------------------------------------------------------------

_UNKNOWN = "UNKNOWN"
_DEAD = "DEAD"


def _member_is(proxy: Any, states: Sequence[str]) -> Truth:
    """Three-valued ``proxy.is_(*states)``: unknown while the proxy is UNKNOWN (unless
    UNKNOWN itself is asked for)."""
    if proxy.state == _UNKNOWN and _UNKNOWN not in states:
        return None
    return bool(proxy._in_state(states))


NameKind = Literal["state", "parameter"]


@dataclass(frozen=True)
class RelatedName:
    """A state or parameter of another machine that a predicate names."""

    rel: Relationship
    kind: NameKind
    name: str
    text: str
    """The predicate that names it, as written."""

    def problem(self, machine: Any) -> str | None:
        """What is wrong with the name, if the related machine has no such state or
        parameter (``None``: nothing, or not known yet).

        Args:
            machine: The machine that holds the relationship.
        """
        related = self.rel.__get__(machine, type(machine))
        if self.rel.kind == "children":
            return name_problem(list(related), self.kind, self.name, self.rel.attr)
        return name_problem([related], self.kind, self.name)


def name_problem(
    members: Sequence[Any], kind: NameKind, name: str, group: str | None = None
) -> str | None:
    """What is wrong with ``name``, if no machine of ``members`` has a state (or parameter)
    called so, by the descriptions they publish; ``None`` if one has it, or while a
    description that could settle it is still to come.

    Args:
        members: Proxies of the machines.
        kind: ``"state"`` or ``"parameter"``.
        name: The name to look for (``DEAD`` and ``UNKNOWN`` pass as states).
        group: What to call the members, if they are a group.
    """
    if kind == "state" and name in (_DEAD, _UNKNOWN):
        return None
    known: dict[str, None] = {}
    waiting = False
    for m in members:
        if m.meta is None:
            waiting = waiting or m.state != _DEAD  # a dead one may never answer
            continue
        names = m.meta.states if kind == "state" else [p.name for p in m.meta.params]
        if name in names:
            return None
        known.update(dict.fromkeys(names))
    if waiting or all(m.meta is None for m in members):
        return None
    who = f"{members[0].name} has no" if group is None else f"no machine of {group} has a"
    close = difflib.get_close_matches(name, known, n=1)
    hint = f"did you mean {close[0]!r}?" if close else f"it has {', '.join(known) or 'none'}"
    return f"{who} {kind} {name!r}: {hint}"


def _state_names(rel: Relationship, states: Sequence[str], text: str) -> Iterator[RelatedName]:
    return (RelatedName(rel, "state", s, text) for s in states)


def _with_problems(detail: str, names: Iterable[RelatedName], machine: Any) -> str:
    return "; ".join([detail, *(p for n in names if (p := n.problem(machine)))])


def _proxy_detail(proxy: Any) -> str:
    if proxy.excluded:
        return f"{proxy.name} is excluded"
    return f"{proxy.name} is {proxy.state}"


GROUP_NAMES = 4
"""Members listed by name, per state, when a group is described; more are counted."""


def _group_detail(group: Any) -> str:
    """``on: HV::ch00, HV::ch01; tripped: HV::ch02; excluded: HV::ch03``."""
    by_state: dict[str, list[str]] = {}
    for m in group:
        by_state.setdefault("excluded" if m.excluded else m.state, []).append(m.name)
    return "; ".join(
        f"{state}: {', '.join(names) if len(names) <= GROUP_NAMES else f'{len(names)} machines'}"
        for state, names in by_state.items()
    )


class StateIs(Predicate):
    """``rel.is_(*states)``: the related machine is in one of ``states``.

    False for an excluded child; unknown while the related machine is UNKNOWN.
    """

    def __init__(self, rel: Relationship, states: Sequence[str]) -> None:
        """
        Args:
            rel: The relationship to the machine tested.
            states: State names, any of which makes the predicate true.
        """
        super().__init__()
        self.rel = rel
        self.states = tuple(states)

    def evaluate(self, machine: Any) -> Truth:
        """Whether the related machine of ``machine`` is in one of ``states``.

        Args:
            machine: The machine that holds the relationship.
        """
        proxy = self.rel.__get__(machine, type(machine))
        if proxy.excluded:
            return False
        return _member_is(proxy, self.states)

    def describe(self) -> str:
        """``rel.is_('on', ...)``."""
        return f"{self.rel.attr}.is_({', '.join(map(repr, self.states))})"

    def detail(self, machine: Any) -> str:
        """The related machine's state.

        Args:
            machine: The machine that holds the relationship.
        """
        proxy = self.rel.__get__(machine, type(machine))
        return _with_problems(_proxy_detail(proxy), self.related_names(), machine)

    def related_names(self) -> Iterator[RelatedName]:
        """The states asked for."""
        return _state_names(self.rel, self.states, self.describe())


class IsDead(Predicate):
    """``rel.is_dead()``: the related machine is DEAD (unknown while UNKNOWN)."""

    def __init__(self, rel: Relationship) -> None:
        """
        Args:
            rel: The relationship to the machine tested.
        """
        super().__init__()
        self.rel = rel

    def evaluate(self, machine: Any) -> Truth:
        """Whether the related machine of ``machine`` is DEAD.

        Args:
            machine: The machine that holds the relationship.
        """
        proxy = self.rel.__get__(machine, type(machine))
        if proxy.excluded:
            return False
        if proxy.state == _UNKNOWN:
            return None
        return bool(proxy.is_dead())

    def describe(self) -> str:
        """``rel.is_dead()``."""
        return f"{self.rel.attr}.is_dead()"

    def detail(self, machine: Any) -> str:
        """The related machine's state.

        Args:
            machine: The machine that holds the relationship.
        """
        return _proxy_detail(self.rel.__get__(machine, type(machine)))


class ChildrenPredicate(Predicate):
    """``chans.any(s)`` / ``chans.all(s)`` / ``chans.none(s)`` over non-excluded members,
    in three-valued logic."""

    def __init__(self, rel: Relationship, mode: str, states: Sequence[str]) -> None:
        """
        Args:
            rel: The :class:`~labfsm.Children` relationship.
            mode: ``"any"``, ``"all"`` or ``"none"``.
            states: State names a member is tested against.
        """
        super().__init__()
        self.rel = rel
        self.mode = mode
        self.states = tuple(states)

    def evaluate(self, machine: Any) -> Truth:
        """Combine the members' answers according to ``mode``.

        Args:
            machine: The machine that holds the relationship.
        """
        group = self.rel.__get__(machine, type(machine))
        values = [_member_is(m, self.states) for m in group.active]
        if self.mode == "any":
            return kleene_or(values)
        if self.mode == "all":
            return kleene_and(values)
        return kleene_not(kleene_or(values))  # none

    def describe(self) -> str:
        """``rel.any('on', ...)``."""
        return f"{self.rel.attr}.{self.mode}({', '.join(map(repr, self.states))})"

    def detail(self, machine: Any) -> str:
        """The members by state.

        Args:
            machine: The machine that holds the relationship.
        """
        group = self.rel.__get__(machine, type(machine))
        return _with_problems(_group_detail(group), self.related_names(), machine)

    def related_names(self) -> Iterator[RelatedName]:
        """The states asked for."""
        return _state_names(self.rel, self.states, self.describe())


class CountPredicate(Predicate):
    """``chans.count("on") >= 3``."""

    def __init__(
        self,
        rel: Relationship,
        states: Sequence[str],
        op: Callable[[int, int], bool],
        sym: str,
        n: int,
    ) -> None:
        """
        Args:
            rel: The :class:`~labfsm.Children` relationship.
            states: State names a member is counted in.
            op: The comparison.
            sym: The comparison as written (``">="``).
            n: The number to compare with.
        """
        super().__init__()
        self.rel = rel
        self.states = tuple(states)
        self.op = op
        self.sym = sym
        self.n = n

    def evaluate(self, machine: Any) -> Truth:
        """Compare the count, if it is decided whatever the UNKNOWN members turn out to be.

        Args:
            machine: The machine that holds the relationship.
        """
        group = self.rel.__get__(machine, type(machine))
        values = [_member_is(m, self.states) for m in group.active]
        known = sum(1 for v in values if v is True)
        unknown = sum(1 for v in values if v is None)
        outcomes = {self.op(c, self.n) for c in range(known, known + unknown + 1)}
        return outcomes.pop() if len(outcomes) == 1 else None

    def describe(self) -> str:
        """``rel.count('on') >= 3``."""
        states = ", ".join(map(repr, self.states))
        return f"{self.rel.attr}.count({states}) {self.sym} {self.n}"

    def detail(self, machine: Any) -> str:
        """The members by state.

        Args:
            machine: The machine that holds the relationship.
        """
        group = self.rel.__get__(machine, type(machine))
        return _with_problems(_group_detail(group), self.related_names(), machine)

    def related_names(self) -> Iterator[RelatedName]:
        """The states counted."""
        return _state_names(self.rel, self.states, self.describe())


class CountExpr:
    """``chans.count("on")`` at class level; compare it to build a predicate.

    The comparison is decided only if it holds (or fails) whatever the UNKNOWN members'
    states turn out to be; otherwise it is unknown.
    """

    def __init__(self, rel: Relationship, states: Sequence[str]) -> None:
        """
        Args:
            rel: The :class:`~labfsm.Children` relationship.
            states: State names a member is counted in.
        """
        self.rel = rel
        self.states = tuple(states)

    def _cmp(self, op: Callable[[int, int], bool], sym: str, n: int) -> Predicate:
        return CountPredicate(self.rel, self.states, op, sym, n)

    def __ge__(self, n: int) -> Predicate:
        """Predicate: the count is ``>= n``.

        Args:
            n: The number to compare with.
        """
        return self._cmp(operator.ge, ">=", n)

    def __gt__(self, n: int) -> Predicate:
        """Predicate: the count is ``> n``.

        Args:
            n: The number to compare with.
        """
        return self._cmp(operator.gt, ">", n)

    def __le__(self, n: int) -> Predicate:
        """Predicate: the count is ``<= n``.

        Args:
            n: The number to compare with.
        """
        return self._cmp(operator.le, "<=", n)

    def __lt__(self, n: int) -> Predicate:
        """Predicate: the count is ``< n``.

        Args:
            n: The number to compare with.
        """
        return self._cmp(operator.lt, "<", n)

    def __eq__(self, n: object) -> Predicate:  # type: ignore[override]
        """Predicate: the count is ``== n``.

        Args:
            n: The number to compare with (an ``int``).
        """
        assert isinstance(n, int)
        return self._cmp(operator.eq, "==", n)

    def __ne__(self, n: object) -> Predicate:  # type: ignore[override]
        """Predicate: the count is ``!= n``.

        Args:
            n: The number to compare with (an ``int``).
        """
        assert isinstance(n, int)
        return self._cmp(operator.ne, "!=", n)

    __hash__ = None  # type: ignore[assignment]


# -- parameter predicates -----------------------------------------------------------------


def value_detail(label: str, value: Any, unit: str | None, quality: str, error: str | None) -> str:
    """A reading in words: ``current = 1.2 A``, or why it cannot be used.

    Args:
        label: Name of the parameter.
        value: Its value.
        unit: Its unit.
        quality: Its quality.
        error: Its error message, if any.
    """
    from .runtime import format_value

    if quality == "error":
        return f"{label} cannot be read: {error or 'error'}"
    if quality == "inactive":
        return f"{label} is not polled in this state"
    if quality != "ok":
        return f"{label} is {quality}"
    if value is None:
        return f"{label} has no value yet"
    return f"{label} = {format_value(value, unit)}"


def own_param_detail(machine: Any, name: str) -> str:
    """:func:`value_detail` of one of the machine's own parameters.

    Args:
        machine: The machine.
        name: Parameter name.
    """
    from .params import param_state

    st = param_state(machine, name)
    if st.packed_only and st.quality == "ok":
        return f"{name} is too large to compare"
    unit = type(machine).fsm_params[name].unit
    return value_detail(name, st.value, unit, st.quality, st.error)


class ParamPredicate(Predicate):
    """``current.above(2.0)``: a test of one parameter, of this machine or a related one."""

    def __init__(self, ref: ParamPredicates, test: Callable[[Any], Truth], text: str) -> None:
        """
        Args:
            ref: The parameter.
            test: Called with the machine; returns ``True``, ``False`` or ``None``.
            text: The test as written (``"above(2.0)"``).
        """
        super().__init__()
        self.ref = ref
        self.test = test
        self.text = text

    def evaluate(self, machine: Any) -> Truth:
        """The outcome of the test.

        Args:
            machine: The machine to evaluate on.
        """
        return self.test(machine)

    def describe(self) -> str:
        """``current.above(2.0)``."""
        return f"{self.ref.label}.{self.text}"

    def detail(self, machine: Any) -> str:
        """The parameter's value, or why it cannot be used.

        Args:
            machine: The machine to look at.
        """
        return self.ref._detail(machine)

    def related_names(self) -> Iterator[RelatedName]:
        """The parameter, if it is another machine's."""
        rel = self.ref._relationship
        if rel is not None:
            yield RelatedName(rel, "parameter", self.ref.name, self.describe())


class ParamPredicates:
    """Mixin providing ``above/below/between/equals/outside_limits/unreliable`` on
    parameter refs.

    Subclasses implement :meth:`_read` returning ``(value, quality, limits)``. A value
    whose quality is not ``ok`` makes the comparisons unknown; :meth:`unreliable` is what
    tells it apart.
    """

    name: str
    _relationship: Relationship | None = None
    """The relationship to the machine that has the parameter (``None``: this machine)."""

    @property
    def label(self) -> str:
        """The parameter as written in a predicate. Computed when asked for: predicates are
        built before the class body's names are known."""
        return self.name

    def _read(self, machine: Any) -> tuple[Any, str, tuple[float, float] | None]:
        raise NotImplementedError

    def _detail(self, machine: Any) -> str:
        return own_param_detail(machine, self.name)

    def _pred(
        self, test: Callable[[Any, tuple[float, float] | None], bool], text: str
    ) -> Predicate:
        reader = self._read

        def fn(machine: Any) -> Truth:
            value, quality, limits = reader(machine)
            if quality != "ok" or value is None:
                return None
            try:
                return bool(test(value, limits))
            except TypeError:
                return None

        return ParamPredicate(self, fn, text)

    def above(self, x: float) -> Predicate:
        """Value strictly greater than ``x``.

        Args:
            x: The threshold.
        """
        return self._pred(lambda v, _: v > x, f"above({x!r})")

    def below(self, x: float) -> Predicate:
        """Value strictly lower than ``x``.

        Args:
            x: The threshold.
        """
        return self._pred(lambda v, _: v < x, f"below({x!r})")

    def between(self, a: float, b: float) -> Predicate:
        """``a <= value <= b``.

        Args:
            a: Lower bound (included).
            b: Upper bound (included).
        """
        return self._pred(lambda v, _: a <= v <= b, f"between({a!r}, {b!r})")

    def equals(self, x: Any) -> Predicate:
        """Value equal to ``x``.

        Args:
            x: The value to compare with.
        """
        return self._pred(lambda v, _: v == x, f"equals({x!r})")

    def outside_limits(self) -> Predicate:
        """Value outside the parameter's declared ``limits``."""

        def test(v: Any, limits: tuple[float, float] | None) -> bool:
            return limits is not None and not (limits[0] <= v <= limits[1])

        return self._pred(test, "outside_limits()")

    def unreliable(self) -> Predicate:
        """True when the reading cannot be trusted: its reader failed (quality
        ``error``), or its machine is DEAD.

        The comparisons are *unknown* on such a reading, so a rule on them does not fire
        when the sensor fails. Join this predicate to a trip so that it fails safe:
        ``trip = on.to(fault).when(current.above(2.0) | current.unreliable())`` trips when
        the current is too high *or* cannot be read.

        False while the value has simply not been read yet (just after start-up), while it
        is not polled in the machine's state (``polled_in``), and for an excluded child.
        Unknown only while a related machine is being resynchronised
        (``UNKNOWN``, usually milliseconds), so that a reconnection does not trip.
        """
        return ParamPredicate(self, self._unreliable, "unreliable()")

    def _unreliable(self, machine: Any) -> Truth:
        _, quality, _ = self._read(machine)
        return quality not in ("ok", "inactive")


class OwnParamRef(ParamPredicates):
    """A parameter of the machine itself (``current.above(2.0)`` in the class body)."""

    def __init__(self, param: Param[Any]) -> None:
        """
        Args:
            param: The parameter declared on the machine class.
        """
        self.param = param
        self.name = param.name

    def _read(self, machine: Any) -> tuple[Any, str, tuple[float, float] | None]:
        from .params import param_state

        st = param_state(machine, self.param.name)
        return st.value, st.quality, self.param.limits


# -- the rule engine ----------------------------------------------------------------------


@dataclass(frozen=True)
class Rule:
    """An automatic transition: fire ``event`` when ``predicate`` holds in ``sources``."""

    event: str
    sources: frozenset[str]
    predicate: Predicate
    order: int
    interrupt: bool = True
    """Whether the rule interrupts a command whose callbacks are still running."""


class RuleEngine:
    """Evaluates a machine's rules in declaration order, one firing per cycle."""

    def __init__(self, rules: Sequence[Rule], limit: int = MAX_AUTOMATIC_TRANSITIONS) -> None:
        """
        Args:
            rules: The machine class's rules.
            limit: Automatic transitions allowed per external trigger before
                :class:`~labfsm.RuleLoopError`.
        """
        self.rules = sorted(rules, key=lambda r: r.order)
        self.limit = limit

    def enabled(self, machine: Any, active: set[str]) -> Rule | None:
        """First rule whose source is active and whose predicate holds, or ``None``.

        Args:
            machine: The machine.
            active: Ids of its active states.
        """
        for rule in self.rules:
            if rule.sources & active:
                try:
                    ok = rule.predicate.evaluate(machine) is True
                except Exception:
                    log.exception("predicate %s raised", rule.predicate.describe())
                    ok = False
                if ok:
                    return rule
        return None

    async def run(
        self,
        machine: Any,
        active: Callable[[], set[str]],
        fire: Callable[[Rule], Awaitable[bool]],
        name: str = "",
    ) -> list[str]:
        """Fire automatic transitions until none is enabled.

        ``fire(rule)`` sends the rule's event and returns whether a transition happened
        (``False`` when a guard rejected it, or a callback failed before it).
        Returns the fired events.

        Args:
            machine: The machine.
            active: Returns the ids of its active states (read again after each firing).
            fire: Sends a rule's event (see above).
            name: Machine name, for the error message.

        Raises:
            RuleLoopError: more than ``limit`` transitions fired for this trigger.
        """
        if not self.rules:
            return []
        fired: list[str] = []
        skipped: set[int] = set()
        while True:
            current = active()
            candidate = None
            for rule in self.rules:
                if rule.order in skipped or not (rule.sources & current):
                    continue
                try:
                    ok = rule.predicate.evaluate(machine) is True
                except Exception:
                    log.exception("%s: predicate %s raised", name, rule.predicate.describe())
                    ok = False
                if ok:
                    candidate = rule
                    break
            if candidate is None:
                return fired
            if len(fired) >= self.limit:
                msg = (
                    f"{name}: more than {self.limit} automatic transitions for one trigger "
                    f"(last events: {fired[-5:]}); stopping in state {sorted(current)}"
                )
                log.error(msg)
                raise RuleLoopError(msg)
            if await fire(candidate):
                fired.append(candidate.event)
                skipped.clear()
            else:
                skipped.add(candidate.order)
