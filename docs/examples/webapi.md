# Device with a web API

A switched mains outlet with a web API, and a button on the front that anybody can press. The
machine commands the device and also follows it. Any program or service with an HTTP interface
has the same shape.
[`examples/webapi/outlet.py`](https://github.com/dnicotra/labfsm/blob/main/examples/webapi/outlet.py)

**Shows:** a small HTTP client from the standard library, following a device that others
operate too, a refusal in the device's own words, one status call read into two parameters.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> off
    off --> on : switch_on
    on --> off : switch_off
    off --> on : found_on (it is on)
    on --> off : found_off (it is off)
    on --> offline : lost
    off --> offline : lost
    offline --> on : found_on
    offline --> off : found_off
```

## Run it

```console
$ python examples/webapi/outlet.py
switch_on -> on
it draws 42.0 W
somebody pressed the button -> off
Refused: 409: {"error": "the breaker is open: reset it on the device"}
state: off
unplugged -> offline
plugged in again -> off
$ labfsm run examples/webapi/outlet.py --ui
```

With a real device, give its address in
[`deploy.yaml`](../reference/configuration.md#deployyaml):

```yaml
machines:
  POWER::pump:
    url: http://192.168.1.40
```

## The client

```python
--8<-- "examples/webapi/outlet.py:client"
```

## The machine

```python
--8<-- "examples/webapi/outlet.py:machine"
```

Things to notice:

- **`found_on` and `found_off` follow the device.** They also cover a restart: the machine starts in
  `off`, and moves to `on` at the first poll if the outlet is on, without sending it anything.
- **Commands are in `on_switch_on()`, not in `on_enter_on()`.** The second also runs after `found_on`,
  and would send the device what it has just done.
- **`_switch()` keeps the device's answer.** Otherwise `output` would be `False` until the next poll,
  and `found_off` would switch the machine back at once. See
  [Readings from before the command](../guides/instruments.md#readings-from-before-the-command).
- **`interrupt=False`**: that answer makes `found_on` true while `switch_on` is still running, and a rule
  [interrupts a running command](../guides/commands.md) unless told not to.
- **A refused command leaves the machine in `off`.** `on_switch_on()` runs before the state changes, so
  its exception stops the transition, and the sender gets the device's text in a
  `RemoteError`.

## The session

```python
--8<-- "examples/webapi/outlet.py:session"
```
