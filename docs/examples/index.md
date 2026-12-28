# Examples

Complete, runnable programs. Every one works on a laptop (the instruments are simulated),
runs in CI exactly as shown here, and can be started three ways: as a script, with
`labfsm run FILE --ui`, or split over processes with `--bus` and `--domain`.

| example | shows | domains |
|---|---|---|
| [A heater](hello.md) | the basics: states, a `Monitored`, a `Setting`, one rule | `LAB` |
| [Vacuum interlock](interlock.md) | a `Peer`, a guard and a rule on another machine, hysteresis, a dying process | `VAC`, `HV` |
| [HV ramp](ramp.md) | a long blocking ramp that a trip, `ramp_down` or `abort` interrupts; `fsm_sleep()` | `HV` |
| [HV crate](crate.md) | `Children` with 16 instances, aggregates, concurrent commands, `exclude` | `CRATE`, `HV` |
| [Serial instrument](instrument.md) | a real-driver pattern: SCPI on pyserial, locking, lost links, `reconnect()`, `deploy.yaml` | `BENCH` |
| [Motorised stage](stage.md) | a vendor library with error codes, a movement as a state, `polled_in`, homing | `MOTION` |
| [Instruments sharing a line](serial_bus.md) | three controllers on one RS-485 line, one lock, one of them dropping out | `HEAT` |
| [Instrument that streams](stream.md) | a listening thread, a summary of many samples, noticing silence | `COOLING` |
| [Device with a web API](webapi.md) | HTTP, following a device that people also operate by hand | `POWER` |
| [Command-line program](program.md) | start, follow and stop a process; exit code, progress, log | `ANALYSIS` |
| [DAQ integration](daq.md) | a separate acquisition process, one call read into several parameters (`@reads`), transitional states, run numbers, conditions in the data | `RUN`, `DAQ`, `BIAS` |
| [The example lab](lab.md) | everything together, with a synoptic UI | `LAB`, `PSU`, `TEMP`, `DAQ`, `HV` |
| [A user interface from scratch](custom_ui.md) | a web page of your own as the home page, for any of these examples | |

They need the development version of labfsm, [installed from the
clone](../getting-started/installation.md): several use features that release 1.0.0 does not have.

To wrap something of your own, start from the tables in
[Wrapping instruments](../guides/instruments.md#which-example-to-copy) and
[Wrapping software](../guides/software.md#which-kind-of-program).

```console
$ python examples/crate/crate.py                         # as a script
$ labfsm run examples/crate/crate.py --ui                # hosted, with the web UI
$ labfsm diagram examples/crate/crate.py -o crate.svg      # its diagrams
```
