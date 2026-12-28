# Glossary

The words these pages use with a precise meaning.

## Machines

machine
:   An object with a state, usually standing for one instrument, one program or a group of them. You write
    its class, a `DistributedStateMachine`.

state
:   What the machine is doing: `off`, `ramping`, `fault`. A
    [transitional state](../guides/rules.md#transitional-states) says that something is under way.

event
:   A named request to change state: `switch_on`. Whoever sends one gives a **command**. The state decides
    which events are allowed.

transition
:   The change from a source state to a target state that an event causes.

callback
:   Your code that runs during a transition, found by its name: `on_switch_on()`, `on_enter_off()`
    ([order](../guides/commands.md#where-long-work-goes)).

domain
:   The first half of a machine's name, `PSU` in `PSU::PowerSupply`, and the unit of deployment: a process
    hosts whole domains.

## Running

host
:   To run a machine: poll its readings, carry out its commands, publish its state. `labfsm run` and
    `Tree.local()` do it, by means of a **runtime**.

runtime
:   The part of a process that hosts machines (`DomainRuntime`).

bus
:   What carries messages between machines: a NATS server between processes, or memory inside one.

client
:   A program that operates machines without hosting them: a script with `Tree.connect()`, the command line,
    the web UI.

handle
:   What `tree.get(name)` returns: a client's view of one machine, with its state, its parameters and
    `send()`.

proxy
:   The same inside a machine: `self.psu`, declared as a `Child`, `Children` or `Peer`.

heartbeat
:   The message by which a domain says, every second, that it is alive.

`DEAD`, `UNKNOWN`
:   Shown instead of a state when a machine has stopped answering, and while its state is being fetched
    ([liveness](../concepts.md#liveness-dead-and-unknown)).

snapshot
:   Everything there is to know about a machine in one message. Proxies ask for one whenever they may have
    missed something.

epoch
:   A number that a runtime picks when it starts, so that others notice a restart.

worker thread
:   The thread in which one machine's blocking code runs.

## Parameters

parameter
:   A value that belongs to a machine: a `Monitored` or a `Setting`.

reader
:   The method that reads one parameter, `read_x()`, or several, with `@reads`.

quality
:   Whether a value can be trusted: `ok`, `error`, `inactive` or `stale`
    ([meaning](../guides/parameters.md#reading-parameters)).

limits, range
:   `limits` mark the normal values of a reading and enforce nothing. `range` marks the values a setting
    accepts, and the others are refused.

## Rules

predicate
:   A condition on machines and parameters: `vacuum.is_("good")`, `current.above(2.0)`.

rule
:   A transition that the machine takes by itself when its predicate becomes true, declared with `.when()`.
    Also called an *automatic* transition.

guard
:   A condition, given as `cond=`, without which an event is refused.

unknown
:   The third value of a predicate, besides true and false, when its information is
    [stale](../guides/rules.md#stale-information). No rule fires on it.

interlock
:   A condition under which something must not run. In labfsm, a rule or a guard. What protects people or
    equipment [belongs in hardware](../guides/rules.md#interlocks-and-safety).

## Commands

interrupting event
:   An event marked `.interrupts()`, which cuts a running command short instead of waiting for it.

abort
:   To cut the running command short without changing state.

control action
:   An administrative request that is not an event: `abort`, `exclude`, `include`, `manual`, and the expert
    actions of the local view.

## Sharing

child, parent
:   A parent may command its children, and whoever owns it owns them.

peer
:   A machine that another one only watches.

owner
:   The user who has *taken* a machine. Nobody else can command it.

lease
:   The record of an ownership. It expires unless it is renewed, so a crashed program does not keep a
    machine for ever.

exclude
:   To take a child out of its parent's rules, commands and ownership.

manual mode
:   A machine in manual mode ignores its parent's commands but still counts in its parent's rules.

operator
:   The name under which the web UI sends commands.

overview, local expert view
:   The two parts of the web UI: one for everybody, one only on the PC that hosts the machines.

panel, synoptic
:   A page, or part of one, that shows a machine. A synoptic is a panel drawn over a picture of the setup.
