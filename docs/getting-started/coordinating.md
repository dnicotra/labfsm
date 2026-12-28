# 2. Machines working together

One machine is a nicer driver. Several machines that react to each other are a control
system.

You will learn to:

- let one machine **watch** another, and act on what it sees;
- let one machine **command** a group of others;
- take a broken device out of the group without editing code.

## Children and peers

A machine declares which others it deals with, and how:

| | declared as | can read state and parameters | can send commands | owns it |
|---|---|---|---|---|
| **child** | `Child("DOMAIN::name")`, `Children("DOMAIN::ch{00..15}")` | yes | yes | ownership flows down |
| **peer** | `Peer("DOMAIN::name")` | yes | no | no |

A **child** belongs to its parent: the parent commands it, and whoever owns the parent owns
it. A **peer** is someone else's machine that you only look at — typically for an
interlock.

## An interlock with a peer

An interlock is a condition under which something must not run. Take a vacuum gauge and a high-voltage (HV)
supply: the HV must not ramp up unless the vacuum is good,
and must trip if the vacuum is lost. The two machines live in different domains, so they
could run on different PCs. ([full example](../examples/interlock.md))

```python
--8<-- "examples/interlock/vacuum_hv.py:hv"
```

Three things to notice:

**Predicates on other machines.** `vacuum.is_("good")` is a *predicate*: a condition
evaluated on the HV's current view of the gauge. Predicates are built in the class body
from relationships and parameters:

| predicate | true when |
|---|---|
| `rel.is_("a", "b")` | the related machine is in state `a` or `b` |
| `rel.is_dead()` | the related machine is DEAD (its process stopped answering) |
| `rel.params.x.above(v)`, `.below(v)`, `.between(a, b)`, `.equals(v)`, `.outside_limits()` | the related machine's parameter `x` satisfies it |
| `x.above(v)` ... | the machine's *own* parameter `x` satisfies it |
| `group.any("s")`, `.all("s")`, `.none("s")`, `group.count("s") >= n` | for `Children` groups |

They combine with `|` (or), `&` (and) and `~` (not) — not with Python's `or`/`and`/`not`.

**The same predicate as a guard and as a rule.** In `cond=`, it is a *guard*: the event
`ramp_up` is refused (with python-statemachine's usual `TransitionNotAllowed`) unless the
vacuum is good at that moment. In `.when()`, it is a *rule*: the `trip` transition is taken
automatically whenever the vacuum stops being good.

**Two thresholds.** The gauge becomes `good` below one pressure and stops being good above a higher one.
With a single threshold it would flip back and forth while the pressure hovers around it. This is called
*hysteresis*:

```python
reached = pumping.to(good).when(pressure.below(1e-5))
lost = good.to(pumping).when(pressure.above(1e-4))
```

```console
$ python examples/interlock/vacuum_hv.py
ramp_up refused while vented: Can't Ramp up when in Off.
vacuum good: 9.0e-06 mbar
HV on at 1000 V
vacuum lost -> HV tripped
killing the gauge's process...
gauge DEAD -> HV tripped
```

The last two lines matter: when the gauge's process dies, the HV sees it as `DEAD` within
three heartbeats, `vacuum.is_("good")` becomes false, and the HV trips. Silence is not
taken for "all is well".

!!! info "Rules never fire on stale information"

    Between "DEAD" and "back alive", a machine is briefly `UNKNOWN` while the others fetch
    its current state. During that time `vacuum.is_("good")` is neither true nor false but
    *unknown*, and so is `~vacuum.is_("good")`: no rule fires on it. The
    [rules guide](../guides/rules.md#stale-information) explains this three-valued logic.

!!! warning "Software interlocks are not safety systems"

    A rule reacts within a fraction of a second, but it runs in software on a PC. Anything
    that protects people or expensive equipment must also be enforced in hardware: labfsm is
    the operating layer, not the protection ([why](../guides/rules.md#interlocks-and-safety)).

## A coordinator with children

A crate of 16 HV channels and a machine that powers them as a group. Each channel is an
instance of the same class; the crate addresses all of them with one `Children` attribute.
([full example](../examples/crate.md))

```python
--8<-- "examples/crate/crate.py:crate"
```

**Commands go down.** In `on_power_on`, `ch.send("switch_on")` sends an event to a child
and waits for its verdict, wherever that child runs. `self.chans.active` skips excluded
channels.

**States come up.** The rules read the children's states: `chans.all("on")`,
`chans.any("off", "tripped")`, `chans.count("tripped") >= 3`. When a channel trips by itself,
the crate's view of it changes, the crate's rules are re-evaluated, and the crate moves to
`partial` — nobody had to tell it.

```console
$ python examples/crate/crate.py
crate on | 16 on
ch03 tripped -> crate partial
ch03 excluded -> crate on | excluded: ['HV::ch03']
three more trips -> crate fault | 12 on, 4 tripped
power_off -> crate off | 15 off, 1 tripped
```

**Excluding a child.** After `tree.exclude("CRATE::crate", "HV::ch03")`, the broken channel
no longer counts in the crate's aggregates and receives no commands from it, so the crate is
`on` again with 15 channels. That is how you take a misbehaving device out of an automated
sequence without editing code.

Several instances of one class are declared like this:

```python
MACHINES = [Crate, *[instance(Channel, name=f"ch{i:02d}", number=i) for i in range(16)]]
```

`instance(cls, name=..., **kwargs)` names each instance (`HV::ch00` ... `HV::ch15`) and
passes its constructor arguments.

## When do rules fire?

Whenever something they depend on changes: another machine's state or parameters, or the machine's own. The
machine then goes through its rules **in the order you declared them** and takes the first one that applies.
It repeats this until none does. A rule does not wait for a running command either: a trip
[interrupts](../guides/commands.md) a ramp.

The [rules guide](../guides/rules.md) has the details, and what to do when a rule does not fire.

## Recap

- A **`Child`** or **`Children`** can be commanded; a **`Peer`** can only be watched.
- **Predicates** such as `vacuum.is_("good")` describe other machines. As `cond=` they are **guards**, which
  refuse an event. In `.when()` they are **rules**, which fire one.
- A machine whose process dies becomes `DEAD`, and rules act on that too.
- **Excluding** a child takes it out of its parent's rules and commands.

**Next:** [going distributed →](distributed.md)
