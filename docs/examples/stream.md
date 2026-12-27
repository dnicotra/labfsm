# Instrument that streams

A flow meter that sends a line a hundred times a second, whether anybody asks or not. Scales,
GPS receivers, Geiger counters and microcontrollers that `print()` do the same.
[`examples/stream/flow_meter.py`](https://github.com/dnicotra/labfsm/blob/main/examples/stream/flow_meter.py)

**Shows:** a listening thread between the port and the machine, a summary instead of every
sample, noticing silence, a machine with no commands, hysteresis, `reconnect()`.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> silent
    silent --> flowing : flows (above 2)
    silent --> blocked : blocks (below 1)
    flowing --> blocked : blocks
    blocked --> flowing : flows
    flowing --> silent : lost
    blocked --> silent : lost
```

## Run it

```console
$ python examples/stream/flow_meter.py
flowing: 3.0 L/min, the mean of 48 lines
the filter clogs -> blocked
cable pulled -> silent | TimeoutError: the flow meter is silent
cable back -> flowing
$ labfsm run examples/stream/flow_meter.py --ui
```

## The listener

```python
--8<-- "examples/stream/flow_meter.py:listener"
```

## The machine

```python
--8<-- "examples/stream/flow_meter.py:machine"
```

Things to notice:

- **The thread only collects.** `read_stream()` empties the collection every half second, like any
  other reader. A port read only when polled would fall behind: its buffer fills with old lines.
- **The bus carries two updates a second, not a hundred**, and the mean is a better number than any
  single line. For the raw samples, write a file from the thread or see
  [Integrating a DAQ](../guides/daq.md).
- **Silence raises.** An instrument that is asked and does not answer gives an error by itself. One
  that talks by itself just stops, and its last value would look good for ever.
- **`split()` raises `ValueError`** on an empty or incomplete line, and the thread goes on. The first
  line is often half a line.

## The session

```python
--8<-- "examples/stream/flow_meter.py:session"
```
