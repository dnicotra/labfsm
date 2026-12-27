# Motorised stage

One axis of a motion controller, behind a vendor's library: the calls return at once while the
motor is still running, errors are numbers, and positions are motor steps.
[`examples/stage/linear_stage.py`](https://github.com/dnicotra/labfsm/blob/main/examples/stage/linear_stage.py)

**Shows:** an adapter around a vendor library, a movement as a transitional state,
a reading polled only while it matters
([`polled_in`](../guides/parameters.md#polling-only-in-some-states)), an
[event argument](../guides/arguments.md) with a range, homing, `fsm_resume()`.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> unhomed
    unhomed --> homing : home
    ready --> homing : home
    homing --> ready : homed (not busy)
    ready --> moving : move(to)
    moving --> ready : arrived (not busy)
    moving --> ready : stop
    homing --> unhomed : stop
    homing --> fault : failed (error code)
    moving --> fault : failed
    fault --> homing : home
```

## Run it

```console
$ python examples/stage/linear_stage.py
home -> homing
move to 25 mm -> moving
arrived at 25.0 mm
refused: move: to: 250.0 is outside range [0, 100]
stop on the way -> ready
jammed -> fault | StageError: motor stalled
restarted -> ready, no need to home again
$ labfsm run examples/stage/linear_stage.py --ui
```

## The adapter

```python
--8<-- "examples/stage/linear_stage.py:adapter"
```

## The machine

```python
--8<-- "examples/stage/linear_stage.py:machine"
```

Things to notice:

- **The adapter comes first.** Error codes become exceptions and steps become millimetres in
  one small class. The machine then reads like the lab, and an error code that nobody checks
  cannot slip by.
- **`busy` is read only in `homing` and `moving`.** Before the move the stage was not busy. If
  `busy` were read all the time, `arrived` would find that old value on entering `moving` and end
  the move before it had begun. See
  [Readings from before the command](../guides/instruments.md#readings-from-before-the-command).
- **An error code trips the machine** through `busy.unreliable()`: the adapter raises, so the
  reading has quality `error`.
- **`stop` needs no `.interrupts()`.** `move` returns at once, so no command is running that it
  would have to interrupt. A move done in a blocking loop is the
  [HV ramp](ramp.md) case.
- **`unhomed` is a state**, so nobody can `move` before the position means something. After a
  restart of the program `fsm_resume()` asks the controller, which still knows its reference.

## The session

```python
--8<-- "examples/stage/linear_stage.py:session"
```
