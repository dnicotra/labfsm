# Testing

Machines are easy to test because they don't need the network, the hardware or even a
runtime. labfsm gives you three levels:

| level | how | good for |
|---|---|---|
| plain object | `Heater()` — just python-statemachine | transitions, guards, callbacks |
| local tree | `Tree.local(...)`, or the `tree` fixture | parameters, rules, relationships, failures |
| distributed | `labfsm run` processes + `Tree.connect` | deployment, the real bus |

## Set up

Enable labfsm's pytest plugin in your `conftest.py`, and use `pytest-asyncio` in auto mode:

```python title="conftest.py"
pytest_plugins = ["labfsm.testing"]
```

```toml title="pyproject.toml"
[tool.pytest.ini_options]
asyncio_mode = "auto"
```

## A complete test file

These are the tests next to the [heater example](../examples/hello.md), run in CI:

```python title="examples/hello/test_heater.py"
--8<-- "examples/hello/test_heater.py"
```

### The fixtures

`tree`
:   A started `Tree.local` of the machines named by `@pytest.mark.machines(...)`; keyword
    arguments of the marker go to `Tree.local` (use a short `hb_interval` so failures are
    detected quickly). Closed after the test.

`tree_factory`
:   `await tree_factory(*machines, **kwargs)` builds and starts trees inside the test; all
    are closed afterwards.

`fsm_registry`
:   Automatic: each test gets a fresh registry of machine classes.

### Driving and waiting

```python
handle = await tree.get("LAB::Heater")
await handle.send("switch_on")                         # returns the new state
await handle.params.target.set(60)                     # returns the accepted value
await handle.wait_for("overheated", timeout=5)         # one of several states
await handle.wait_param("temperature", lambda v: v > 50, timeout=5)
await tree.settle()                                    # nothing pending anywhere
tree.machine("LAB::Heater")                            # the machine object itself
```

Prefer waiting for a condition over sleeping: rules and polls run on their own schedule.

To test an interruption, start the long command as a task, act while it runs, then check
both commands:

```python
ramp = asyncio.create_task(hv.send("ramp_up"))
await hv.wait_for("ramping")
assert await hv.send("ramp_down") == "off"             # did not wait for the ramp
with pytest.raises(CommandInterrupted):
    await ramp
```

([more](commands.md#testing-interruptions)).

### Fault injection

| call | simulates |
|---|---|
| `await tree.kill("LAB")` | the process hosting domain `LAB` crashes (no `fsm_shutdown()`) |
| `await tree.revive("LAB")` | it restarts (fresh machines, new incarnation) |
| `await tree.disconnect("LAB")` / `tree.reconnect("LAB")` | its network connection drops / comes back |
| a `Setting` on the machine that drives the simulator | an instrument misbehaving (`sim_runaway`, `sim_leak`); a setting write waits for a running command, unless the setting is `immediate` |
| changing the simulator object directly (`tree.machine(...).hw.spark_at = 600`) | the same, at any moment |
| replacing a driver method on `tree.machine(...)` | a driver raising errors |

## Simulated instruments

Give machines a simulator so they run without hardware — in tests, in demos, on a laptop.
`labfsm.sim.FakeInstrument` is a SCPI-flavoured base: `write("VOLT 5")` stores a register,
`query("VOLT?")` reads it, every call blocks for `latency` seconds like a real driver, and
`fail()` / `heal()` inject faults. Override `compute()` for derived values. From the example
lab:

```python title="examples/lab/lab_devices.py"
--8<-- "examples/lab/lab_devices.py:psu"
```

!!! tip "Drive simulators through Settings"

    A `sim_*` Setting (like the lab's `sim_load` or the heater's `sim_runaway`) lets tests,
    the CLI and the UI provoke faults the same way — even when the machine runs in another
    process, where you cannot reach the simulator object.

## Testing across processes

The same tests can run against real processes on a real bus. This project's own test suite
does it for the example lab: a fixture starts a `nats-server`, launches three
`labfsm run ... --domain ...` processes, and hands the tests a `Tree.connect` client. See
`tests/conftest.py` (`NatsLab`) and `tests/test_lab.py`; the tests are parametrised so each
one runs both in-process and distributed.

To run the tests of labfsm itself, see [Contributing](../contributing.md#run-the-tests).
