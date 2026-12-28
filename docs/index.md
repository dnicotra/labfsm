---
hide:
  - navigation
---

# labfsm

**A lightweight, pure-Python way to run hierarchical, distributed state machines with their
key parameters — for when Tango Controls or EPICS is too much.**

You have a lab: a power supply here, a chiller there, a digitizer on another PC. Each one
has a few states (*off*, *on*, *fault*), a few values worth watching (voltage, temperature,
event rate) and a few settings. Something has to switch them on in the right order, stop
the run when one of them trips, and show everybody what is going on.

`labfsm` lets you write each instrument as a [python-statemachine](https://python-statemachine.readthedocs.io/)
class, run it on whichever PC the instrument is plugged into, and coordinate them with
higher-level machines — in the style of CERN's SMI++: **commands go down, states go up,
and rules react to what the children are doing.**

Here is a complete program: a power supply that protects itself, and a measurement that switches it on
and notices when it trips.

```python title="quickstart.py"
--8<-- "examples/quickstart/quickstart.py"
```

Nothing in it needs hardware or a server, so you can run it now:

```console
$ pip install labfsm
$ python quickstart.py
configure -> ready | supply: on
supply: fault -> measurement: error
```

At 25 V the supply draws more than 2 A. Its `trip` rule moves it to `fault`, and the measurement's
`to_error` rule reacts to that. Nobody sent either of them a command.

The two classes run unchanged **in one process**, as here, or **on two PCs** that talk through a
[NATS](https://nats.io) server. Nothing in them mentions the network.

<div class="grid cards" markdown>

-   :material-rocket-launch: **Get started**

    ---

    Install it, then learn it in four steps, from an empty file to a distributed lab.

    [:octicons-arrow-right-24: Tutorial](getting-started/index.md)

-   :material-book-open-variant: **Learn the concepts**

    ---

    Domains, children and peers, `.when()` rules, parameters, liveness, ownership.

    [:octicons-arrow-right-24: Concepts](concepts.md)

-   :material-flask: **See examples**

    ---

    A heater, a vacuum interlock, an HV crate, a serial instrument, a DAQ, a whole lab.

    [:octicons-arrow-right-24: Examples](examples/index.md)

-   :material-hammer-wrench: **Do something specific**

    ---

    Wrap an instrument, write a rule, build a panel, test, deploy, find out what is wrong.

    [:octicons-arrow-right-24: Guides](guides/index.md)

-   :material-console: **Look things up**

    ---

    The command line, configuration files, the Python and UI APIs, every term in a glossary.

    [:octicons-arrow-right-24: Reference](reference/index.md)

</div>

## What you get

<div class="grid" markdown>

:material-state-machine: **It is python-statemachine**
{ .card }

States, transitions, guards, callbacks, `TransitionNotAllowed`, diagrams: everything keeps
working. Without a runtime, a `DistributedStateMachine` *is* a `StateMachine`.

:material-sitemap: **Hierarchy**
{ .card }

`Child`, `Children("HV::ch{00..15}")` and read-only `Peer` relationships; commands down,
states up, group aggregates such as `chans.any("tripped")`.

:material-lightning-bolt: **Rules**
{ .card }

`.when(predicate)` makes a transition automatic. Predicates compose with `| & ~`, double
as guards, and never fire on stale information.

:material-gauge: **Parameters**
{ .card }

`Monitored` values polled from your driver and `Setting`s validated before they reach it, with units,
limits, quality and live trends.

:material-lan-disconnect: **Robust distribution**
{ .card }

Heartbeats, `DEAD` and `UNKNOWN`, sequence numbers, snapshot resynchronisation — tested by
killing processes and cutting the network at random.

:material-account-lock: **Ownership**
{ .card }

Take and release machines, ownership flowing down the tree, excluding a child, manual mode
— the SMI++ way of sharing a lab.

:material-monitor-dashboard: **Web UI**
{ .card }

Generated panels for every machine, per-machine layouts, and hand-drawn HTML synoptics with
hot reload. Or bring [your own interface](guides/custom-ui.md), in any language.

:material-console-line: **Command line**
{ .card }

`labfsm run`, `labfsm tree`, `labfsm send`, `labfsm watch`, `labfsm take`, `labfsm diagram`... everything
the UI can do, scriptable.

</div>

![The example lab's synoptic](assets/screenshots/ui-synoptic.png){ .screenshot }
*The example lab's synoptic page: a chiller, a power supply, a digitizer and four HV
channels, coordinated by a `Measurement` machine — all of it simulated, so you can run it
right now.*

## Is it for you?

`labfsm` is for small to medium setups: a test bench, a detector prototype, a lab with a handful
of instruments on a few PCs, run by the people who also write the analysis code. It is
deliberately small: no historian, no alarm system, no free-standing datapoints, no
authentication. If you need those, you probably need [Tango or EPICS](why-not-tango-epics.md).

Still here? [Install labfsm](getting-started/installation.md) and run the lab in the picture.
