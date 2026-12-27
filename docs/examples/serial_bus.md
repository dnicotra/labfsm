# Instruments sharing a line

Three heater controllers on one RS-485 pair, told apart by their address. Modbus devices, GPIB
instruments behind one adapter and daisy-chained pumps are the same case.
[`examples/serial_bus/heaters.py`](https://github.com/dnicotra/labfsm/blob/main/examples/serial_bus/heaters.py)

**Shows:** one machine per instrument over one shared connection, a lock around each
question and answer, one class with several [instances](../reference/api.md#labfsm.instance), an instrument that drops out
alone, a custom `predicate`.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> off
    off --> heating : switch_on
    heating --> stable : settled
    stable --> heating : drifted
    heating --> off : switch_off
    stable --> off : switch_off
    off --> offline : lost (no answer)
    heating --> offline : lost
    stable --> offline : lost
    offline --> off : back
```

## Run it

```console
$ python examples/serial_bus/heaters.py
three setpoints, one line: zone1 stable, zone2 stable, zone3 stable
unplugged: zone1 stable, zone2 offline, zone3 stable | TimeoutError: no answer from address 2
plugged in again: zone1 stable, zone2 off, zone3 stable
$ labfsm run examples/serial_bus/heaters.py --ui
```

## The line

```python
--8<-- "examples/serial_bus/heaters.py:line"
```

## The machine

```python
--8<-- "examples/serial_bus/heaters.py:machine"
```

Things to notice:

- **Each machine has its own worker thread**, so three machines would talk on the line at the same
  time. The lock in `Line` makes each question and its answer one unit. The simulated line raises
  an error on a collision: remove the `with self.lock` lines to see it.
- **`Line.shared(port)` opens the port once.** It works because all the machines run in the same
  process. Two processes cannot share a serial port: host the whole line in one
  (one `--domain`).
- **A silent instrument slows the others down**, because they wait for its timeout. Keep the
  timeout short, and poll no faster than the line can carry: here three machines, two
  registers each, every 0.1 s.
- **`back` switches the heater off.** While it was unreachable nobody knew what it was doing, so
  the machine makes `off` true instead of assuming it.
- **No command in `on_enter_off()`**: it would run at start, and an unplugged controller would then
  keep the whole program from starting.

## The session

```python
--8<-- "examples/serial_bus/heaters.py:session"
```
