# Getting started

This tutorial takes about an hour and starts from an empty file. Every step runs on a laptop: the
instruments are simulated, and only step 3 needs a server.

You should know Python classes. You need not know state machines, `asyncio` or control systems.

First, **[install labfsm](installation.md)** and run the example lab. Then:

1. **[Your first machine](first-machine.md)** — write a machine for one instrument: states, a reading,
   a setting, a rule. Operate it from Python and from the browser.
2. **[Machines working together](coordinating.md)** — a coordinator with children, a peer
   interlock, rules on other machines' states and parameters.
3. **[Going distributed](distributed.md)** — the same code over NATS in several processes;
   what happens when one of them dies.
4. **[Operating the lab](operating.md)** — the web UI, the command line, and sharing the lab
   with ownership.

After that, the [concepts](../concepts.md) page explains how it all works, the
[guides](../guides/index.md) go deeper into each topic, and the [examples](../examples/index.md)
are complete programs to copy from.

!!! tip "Already know python-statemachine?"

    You know most of labfsm already. A `DistributedStateMachine` is a `StateMachine`
    with three additions — a **domain**, **parameters** and **relationships** — and one new
    method on transitions, **`.when()`**. Skim [Your first machine](first-machine.md), then
    jump to [Machines working together](coordinating.md).
