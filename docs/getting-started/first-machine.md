# 1. Your first machine

In this step you write a machine for one instrument, a heater, starting from an empty file.
The heater is simulated, so all you need is labfsm [installed](installation.md).

You will learn to:

- declare the **states** of an instrument and the **events** that change them;
- read values from it (**`Monitored`**) and write values to it (**`Setting`**);
- make it protect itself with a **rule**;
- operate it from Python and from the browser.

## States and events

Create a file `heater.py`:

```python title="heater.py"
--8<-- "examples/tutorial/heater1.py"
```

Run it:

```console
$ python heater.py
  (power off)
state: off | events allowed: ['switch_on']
  (power on)
switch_on -> heating
  (power off)
switch_off -> off
```

The class says what a heater *is*:

- **States.** The heater is always in exactly one, `off` or `heating`. It starts in the one marked
  `initial=True`.
- **Events.** `switch_on = off.to(heating)` declares an event, `switch_on`, that moves the heater
  from `off` to `heating`. In any other state it is refused.
- **Callbacks.** labfsm finds them by name. `on_switch_on()` runs during the event `switch_on`, and
  `on_enter_off()` whenever the heater enters `off`. That includes the start, which is why the output
  begins with `(power off)`: a machine begins by making its initial state true.
- **`domain="LAB"`** is the first half of the machine's full name, `LAB::Heater`. Machines are deployed
  by domain, which matters only in [step 3](distributed.md).

And `main()` operates it:

- **`Tree.local(Heater)`** hosts the machine in this process.
- **`tree.get(...)`** returns a **handle**, with the machine's state and a way to send it events. You would
  get the same object for a machine running on another PC.
- **`await heater.send("switch_on")`** sends an event, waits until it is done and returns the new state.

!!! note "This is python-statemachine"

    States, events and callbacks come from
    [python-statemachine](https://python-statemachine.readthedocs.io/), and everything it documents
    works here. labfsm adds the domain, and the two things that follow: parameters and rules.

??? question "Why `async` and `await`?"

    A lab does many things at once: it polls instruments, runs commands and watches for trouble.
    Python's `asyncio` does that in one program. In scripts, put `await` before the calls that talk to
    a machine, and start the program with `asyncio.run(main())`. The machine itself can stay plain
    Python, as this one. If you would rather not use `asyncio` at all, a script can use
    [`SyncTree`](../guides/custom-ui.md#without-asyncio).

## Readings and settings

A heater has a temperature to read and a target to set. Replace the file with this version. The
highlighted lines are the new part of the machine:

```python title="heater.py" hl_lines="31 32 34 35 36 38 39 41 42"
--8<-- "examples/tutorial/heater2.py"
```

```console
$ python heater.py
heating: 50.4 °C
rejected: target: 90.0 is outside range [20, 70]
```

(labfsm also logs the refusal.)

`SimulatedHeater` plays the instrument. With real hardware, `self.hw` would be your driver, opened in
`__init__` before `super().__init__()`.

**`temperature` is a `Monitored`**: a value read from the instrument. labfsm calls `read_temperature()`
every 0.2 s and publishes the result when it changes. `limits` is for the eye: the web page shows the
value in red outside them.

**`target` is a `Setting`**: a value you write. Whoever writes it, the value is first checked against its
type and `range`. Only then is `write_target(value)` called. A value out of range raises
`SettingRejected`, and the instrument never sees it.

The names make the connection: `read_` or `write_`, followed by the parameter's name.

The handle gives access to both:

| to... | write |
|---|---|
| read a value | `heater.params.temperature.value` |
| write a setting | `await heater.params.target.set(55)` |
| wait for a value | `await heater.wait_param("temperature", lambda v: v > 50)` |
| wait for a state | `await heater.wait_for("off")` |

!!! note "Slow drivers are fine"

    A real `read_temperature()` waits for the instrument, often for many milliseconds. Write it as a plain
    function. labfsm runs it in a thread that belongs to this machine, so a slow instrument holds up
    nothing else.

## A rule

What if the heater's relay sticks, and it keeps heating? The machine can watch the temperature and act by
itself. That takes a third state and one line:

```python hl_lines="3 5"
off = State(initial=True)
heating = State()
overheated = State()

overheat = heating.to(overheated).when(temperature.above(75))
reset = overheated.to(off)
```

`.when(...)` makes a transition **automatic**. Nobody sends `overheat`: the machine takes it as soon as it
is `heating` and the temperature is above 75 °C.

This is the whole machine, with a `sim_runaway` setting that makes the simulated relay stick:

```python title="heater.py"
--8<-- "examples/hello/heater.py:machine"
```

The repository has the complete file, with the simulation and a `main()`:
[`examples/hello/heater.py`](../examples/hello.md). Run it from your clone, to see the rule at work:

```console
$ python examples/hello/heater.py
state: off | events allowed: ['switch_on']
switch_on -> heating
temperature 50.4 °C
rejected: target: 90.0 is outside range [20, 70]
simulating a stuck relay...
state: overheated at 88.9 °C
reset -> off
```

## In the browser

So far a script hosted the machine, and the machine ended with it. `labfsm run` hosts the machines of a
file until you stop it, and `--ui` adds a web page:

```console
$ labfsm run examples/hello/heater.py --ui
```

Open <http://localhost:8080> and click **LAB::Heater**. labfsm made this panel from the class:

![The heater's panel](../assets/screenshots/ui-heater.png){ .screenshot width="560" }

Try it: press **switch on**, change the target, tick `sim_runaway` and watch the rule act. Press
++ctrl+c++ in the terminal to stop.

## Recap

- A machine is a class with **states**, **events** and callbacks, in a **domain**.
- A **`Monitored`** `x` is polled from `read_x()`. A **`Setting`** `x` is checked, then given to
  `write_x()`.
- **`.when()`** turns a transition into a **rule**, which the machine takes by itself.
- `Tree.local()` hosts machines in a script, `labfsm run` until you stop it. A **handle** operates them.

One heater that looks after itself is useful. The point of labfsm is several machines that look after each
other.

**Next:** [machines working together →](coordinating.md)
