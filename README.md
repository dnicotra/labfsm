# labfsm

[![CI](https://github.com/dnicotra/labfsm/actions/workflows/ci.yml/badge.svg)](https://github.com/dnicotra/labfsm/actions/workflows/ci.yml)
[![Docs](https://github.com/dnicotra/labfsm/actions/workflows/docs.yml/badge.svg)](https://dnicotra.github.io/labfsm/)

**📖 Documentation: <https://dnicotra.github.io/labfsm/>**

**A lightweight, pure-Python way to run hierarchical, distributed state machines with their
key parameters — for when Tango Controls or EPICS is too much.**

`labfsm` extends [python-statemachine](https://github.com/fgmacedo/python-statemachine)
so that state machines can run in different processes or on different PCs and coordinate
in the style of CERN's SMI++: commands go down, states go up, and "when" rules react to
what the children are doing. Each instrument (power supply, chiller, digitizer...) gets its
own machine on whichever PC it is plugged into; higher-level machines coordinate them; a web
UI gives an overview and local expert access.

```python
import asyncio

from labfsm import Child, DistributedStateMachine, Monitored, Setting, State, Tree


class PowerSupply(DistributedStateMachine, domain="PSU"):
    off = State(initial=True)
    on = State()
    fault = State()

    switch_on = off.to(on)
    switch_off = on.to(off)
    reset = fault.to(off)

    current = Monitored(float, unit="A", every=0.2)  # polled: calls read_current()
    v_set = Setting(float, unit="V", range=(0, 30), default=0.0)  # checked before it is written

    trip = on.to(fault).when(current.above(2.0))  # a rule: fires by itself

    def read_current(self) -> float:  # your driver call goes here
        return self.v_set / 10  # this one pretends to feed a 10 ohm load


class Measurement(DistributedStateMachine, domain="LAB"):
    idle = State(initial=True)
    ready = State()
    error = State()
    psu = Child("PSU::PowerSupply")  # may run on another PC

    configure = idle.to(ready)
    recover = error.to(idle)
    to_error = ready.to(error).when(psu.is_("fault") | psu.is_dead())

    async def on_configure(self) -> None:
        await self.psu.params.v_set.set(12)  # commands go down...
        await self.psu.send("switch_on")


async def main() -> None:
    async with Tree.local(Measurement, PowerSupply) as tree:  # both in this process
        lab = await tree.get("LAB::Measurement")
        psu = await tree.get("PSU::PowerSupply")
        print("configure ->", await lab.send("configure"), "| supply:", psu.state)

        await psu.params.v_set.set(25)  # 2.5 A: too much
        await lab.wait_for("error")  # ...states come up
        print("supply:", psu.state, "-> measurement:", lab.state)


if __name__ == "__main__":
    asyncio.run(main())
```

```console
$ pip install labfsm
$ python quickstart.py
configure -> ready | supply: on
supply: fault -> measurement: error
```

The same code runs in one process (in-memory bus) or across machines (NATS), unchanged.

## Try the example lab

Python 3.11 or later. Clone this repository for its examples, and install labfsm from it (the examples
follow the development version, and some need more than the latest release has):

```console
$ git clone https://github.com/dnicotra/labfsm.git && cd labfsm
$ python -m venv .venv && . .venv/bin/activate
$ pip install -e ".[nats,ui]"
$ labfsm run examples/lab/lab.py --ui
labfsm: UI on http://0.0.0.0:8080/ (local view: http://127.0.0.1:8081/local)
labfsm: hosting LAB::Measurement, PSU::PowerSupply, TEMP::Chiller, ... on memory://
```

Open <http://localhost:8080/>: the example lab's synoptic. Press **Configure**, wait for the
chiller to become *stable*, press **Start**. The lab is simulated: no hardware needed.

Then split it across processes. Start a [nats-server](https://github.com/nats-io/nats-server/releases)
with JetStream (`nats-server -js`), and in three terminals:

```console
$ labfsm run examples/lab/lab.py --bus nats://127.0.0.1:4222 -d PSU -d DAQ
$ labfsm run examples/lab/lab.py --bus nats://127.0.0.1:4222 -d TEMP
$ labfsm run examples/lab/lab.py --bus nats://127.0.0.1:4222 -d HV -d LAB --ui
```

and operate it from a fourth (`export LABFSM_BUS=nats://127.0.0.1:4222`, which is also the default):

```console
$ labfsm tree
LAB::Measurement  idle
├─ PSU::PowerSupply  off
├─ TEMP::Chiller  idle
...
$ labfsm send LAB::Measurement configure
ready
$ labfsm watch 'TEMP::*'
$ labfsm take LAB::Measurement --as alice
```

Kill the `TEMP` process: the coordinator sees the chiller go `DEAD` within three heartbeats
and its `.when()` rule puts it in `error`. Restart it: everything resynchronises.

Or drive the tree from Python ([`examples/lab/drive.py`](https://github.com/dnicotra/labfsm/blob/main/examples/lab/drive.py)):

```python
from labfsm import Tree

async def main(bus=None):
    tree = Tree.connect(bus) if bus else Tree.local(*lab.MACHINES)   # same code either way
    async with tree:
        m = await tree.get("LAB::Measurement")
        await m.send("configure")
        await (await tree.get("TEMP::Chiller")).wait_for("stable", timeout=15)
        await m.send("start")
```

```console
$ python examples/lab/drive.py                          # everything in this process
$ python examples/lab/drive.py nats://127.0.0.1:4222    # against the processes above
```

## What you get

- **It is python-statemachine.** States, transitions, guards, callbacks,
  `TransitionNotAllowed` and diagrams keep working; without a runtime a
  `DistributedStateMachine` behaves exactly like a `StateMachine`.
- **Relationships**: `Child`, `Children("HV::ch{00..15}")`, `Peer`; proxies with `.state`,
  `.is_()`, `.send()`, `.params.x.value`, `.params.x.set()`.
- **Rules**: `.when(predicate)` makes a transition automatic; predicates compose with
  `| & ~`, work as `cond=` guards too, and never fire on stale information.
- **Interruptible commands**: a long command doesn't freeze its machine. Rules keep
  running and interrupt it (a trip in the middle of a ramp), `stop = (...).interrupts()`
  doesn't wait in line, and `abort` cuts it short.
- **Parameters belong to machines**: `Monitored` (polled from `read_x()`, or several per
  hardware call with `@reads`), `Setting` (validated writes), with units, limits and a
  quality (`ok`, `stale`, `error`) that rules take into account.
- **Real hardware**: blocking drivers run in one worker thread per machine;
  `fsm_resume()` picks up the hardware's state after a restart, `fsm_shutdown()` leaves it
  safe on a normal stop.
- **Robust distribution**: heartbeats, `DEAD`/`UNKNOWN`, sequence numbers, snapshot
  resync, reconnection — tested by a chaos test that kills processes and cuts the network.
- **Ownership** (SMI++ style): take/release leases, propagation down the tree,
  include/exclude, manual mode.
- **CLI** for everything, and a **web UI** with generated panels, per-machine layouts and
  free HTML synoptics with hot reload — no JavaScript build step.

Out of scope, on purpose: free-standing datapoints, archiving, alarm management, high-rate
DAQ, authentication. Parameters can be exported to InfluxDB or Prometheus.

labfsm is the *operating* layer of a lab, not its protection: interlocks that protect
people or equipment must also exist in hardware
([why](https://dnicotra.github.io/labfsm/guides/rules/#interlocks-and-safety)).

## Documentation

The full documentation is at **<https://dnicotra.github.io/labfsm/>**:

- [Getting started](https://dnicotra.github.io/labfsm/getting-started/) — a one-hour tutorial,
  from one machine to a distributed lab.
- [Concepts](https://dnicotra.github.io/labfsm/concepts/) — how it works.
- [Guides](https://dnicotra.github.io/labfsm/guides/) — instruments, rules, long commands,
  parameters, ownership, panels, your own interface, DAQ integration, testing, deployment,
  exporting data, troubleshooting.
- [Reference](https://dnicotra.github.io/labfsm/reference/) — the command line,
  `deploy.yaml`, the Python API, the UI API, a glossary.
- [Examples](https://dnicotra.github.io/labfsm/examples/) — runnable programs:

| example | shows |
|---|---|
| [`examples/hello`](https://github.com/dnicotra/labfsm/blob/main/examples/hello/heater.py) | the basics: states, a reading, a setting, a rule |
| [`examples/interlock`](https://github.com/dnicotra/labfsm/blob/main/examples/interlock/vacuum_hv.py) | a vacuum/HV interlock across two domains |
| [`examples/ramp`](https://github.com/dnicotra/labfsm/blob/main/examples/ramp/hv_ramp.py) | a long ramp that a trip, `ramp_down` or `abort` interrupts |
| [`examples/crate`](https://github.com/dnicotra/labfsm/blob/main/examples/crate/crate.py) | 16 HV channels coordinated with `Children` |
| [`examples/instrument`](https://github.com/dnicotra/labfsm/blob/main/examples/instrument/bench_psu.py) | a SCPI instrument on a serial port |
| [`examples/stage`](https://github.com/dnicotra/labfsm/blob/main/examples/stage/linear_stage.py) | a motorised stage behind a vendor library |
| [`examples/serial_bus`](https://github.com/dnicotra/labfsm/blob/main/examples/serial_bus/heaters.py) | several instruments sharing one serial line |
| [`examples/stream`](https://github.com/dnicotra/labfsm/blob/main/examples/stream/flow_meter.py) | an instrument that sends data without being asked |
| [`examples/webapi`](https://github.com/dnicotra/labfsm/blob/main/examples/webapi/outlet.py) | a device with a web API that people also use by hand |
| [`examples/program`](https://github.com/dnicotra/labfsm/blob/main/examples/program/job.py) | a command-line program: start, progress, exit code, stop |
| [`examples/daq`](https://github.com/dnicotra/labfsm/blob/main/examples/daq/daq_machine.py) | wrapping a separate DAQ process; one status call read into four parameters |
| [`examples/custom_ui`](https://github.com/dnicotra/labfsm/tree/main/examples/custom_ui) | a web page of your own instead of the built-in UI |
| [`examples/lab`](https://github.com/dnicotra/labfsm/blob/main/examples/lab/lab.py) | everything together, with a synoptic UI |

To build the documentation locally: `uv run --only-group docs mkdocs serve`.

## Development

```console
$ uv sync --all-extras --group dev
$ uv run pytest -n auto --dist worksteal         # all tests in parallel, ~30 s
$ uv run pytest -n auto --dist worksteal --slow  # and the chaos test, as CI does
$ uv run ruff check src tests examples && uv run mypy
```

Tests that need NATS look for `nats-server` on `PATH` (or in `NATS_SERVER_BIN`) and skip
themselves without it. More in the
[contributing guide](https://dnicotra.github.io/labfsm/contributing/).

## License

labfsm is free and open-source software under the [MIT License](https://github.com/dnicotra/labfsm/blob/main/LICENSE): you may use,
change and redistribute it, also in closed-source software, as long as you keep the
copyright notice. The web UI ships [htmx](https://htmx.org/) 2.0.4 (Zero-Clause BSD).
