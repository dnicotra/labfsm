# Python API

Every class and function, generated from the source. To learn how they work together, start with the
[tutorial](../getting-started/index.md); for exceptions, see [which error means what](#which-error-means-what). Everything most programs need is importable from `labfsm`:

```python
from labfsm import (
    DistributedStateMachine, State, instance,           # machines
    Child, Children, Peer,                              # relationships
    Monitored, Setting, reads,                          # parameters
    Arg,                                                # event arguments
    predicate, when, interrupts,                        # rules
    Tree, SyncTree, MachineHandle, DomainRuntime,       # running
    DEAD, UNKNOWN,                                      # pseudo-states
    TransitionNotAllowed, NotOwner, CommandInterrupted, # errors...
)
```

## Machines

::: labfsm.DistributedStateMachine
    options:
      members: [fsm_name, active_state_ids, state_name, run_blocking, fsm_sleep, fsm_interrupted, fsm_resume, fsm_shutdown, fsm_default_name]

::: labfsm.instance

::: labfsm.MachineSpec
    options:
      members: [full_name, domain_name]

::: labfsm.when

::: labfsm.interrupts

::: labfsm._compat.WhenTransitionList
    options:
      members: [when, interrupts]

## Relationships

::: labfsm.Child

::: labfsm.Children
    options:
      members: [any, all, none, count, any_dead]

::: labfsm.Peer

::: labfsm.proxies.Relationship
    options:
      members: [is_, is_dead, params]

## Parameters

::: labfsm.Monitored

::: labfsm.Setting
    options:
      members: [validate]

::: labfsm.reads

::: labfsm.params.Param
    options:
      inherited_members: true
      members: [above, below, between, equals, outside_limits, unreliable]

## Event arguments

::: labfsm.Arg

## Rules

::: labfsm.rules.Predicate
    options:
      members: [evaluate, describe]

::: labfsm.predicate

## Running machines

::: labfsm.Tree
    options:
      members: [local, connect, start, close, get, names, watch, machine, host, take, release, exclude, include, set_manual, kill, revive, disconnect, reconnect, settle]

::: labfsm.Change

::: labfsm.SyncTree
    options:
      members: [connect, close, user, get, names, watch, take, release]

::: labfsm.blocking.SyncHandle
    options:
      members: [state, is_, params, owner, allowed_events, meta, manual, send, abort, control, why, wait_for]

::: labfsm.blocking.SyncParam
    options:
      members: [value, quality, error, ts, set]

::: labfsm.MachineHandle
    options:
      inherited_members: true
      members: [state, is_, is_dead, params, owner, allowed_events, meta, manual, excluded_children, send, abort, control, why, wait_for, wait_param]

::: labfsm.proxies.ParamView
    options:
      members: [value, quality, error, ts, limits, set]

::: labfsm.proxies.ChildProxy
    options:
      inherited_members: true
      members: [state, is_, is_dead, params, excluded, send, abort]

::: labfsm.proxies.ChildrenProxy
    options:
      members: [active, excluded, any, all, none, count, states, send]

::: labfsm.DomainRuntime
    options:
      members: [start, stop, on_parameter_change, on_state_change, machine, host, domains]

::: labfsm.ParameterChange

::: labfsm.transport.make_transport

## Errors

### Which error means what

All but the first and the last derive from `DistError`, and can be imported from `labfsm`, except
`BusUnreachable` and `UnknownParameter`, which are in `labfsm.errors`.

| error | what happened | what to do |
|---|---|---|
| `TransitionNotAllowed` | the state does not allow the event, or a guard refused it | look at `handle.allowed_events`, or ask `handle.why(event)` |
| `ArgumentRejected` | an event's argument is missing, unknown or invalid; nothing ran | correct it ([event arguments](../guides/arguments.md)) |
| `SettingRejected` | a setting's value has the wrong type, is out of `range`, or the state is not in `allowed_in` | correct it, or change state first |
| `NotOwner` | somebody else owns the machine, or its parent | ask them, or wait ([ownership](../guides/ownership.md)) |
| `CommandRejected` | the machine refused for another reason, given in the message | read the message |
| `CommandInterrupted` | the command was cut short by a rule, an interrupting event or `abort` | look at the state; what was done is not undone ([interruption](../guides/commands.md)) |
| `CommandTimeout` | no answer in time; the command **still runs** | pass a longer `timeout=`, or `abort` it |
| `MachineDead` | nobody hosts the machine now | start its process, or check its name |
| `RemoteError` | one of the machine's callbacks raised an exception that is not one of these | read its `error_type` and `error_msg`, and the machine's log |
| `UnknownMachine`, `UnknownParameter` | there is nothing with that name | check the name with `labfsm tree` or `labfsm get` |
| `PayloadTooLarge` | the message is larger than the bus accepts | send a summary ([large values](../guides/parameters.md#large-values)) |
| `BusUnreachable` | the server did not answer in time at the start | start it, or correct the address |
| `RuleLoopError` | rules undo each other; it is logged, not raised at you | add hysteresis ([rule loops](../guides/rules.md#rule-loops)) |
| `TimeoutError` (Python's own) | `wait_for()` or `wait_param()` waited in vain | |

::: labfsm.errors
    options:
      show_root_heading: false
      members: [DistError, MachineDead, CommandTimeout, CommandInterrupted, CommandRejected, NotOwner, ArgumentRejected, SettingRejected, RuleLoopError, RemoteError, PayloadTooLarge, BusUnreachable, UnknownMachine, UnknownParameter]

## Testing

::: labfsm.sim.FakeInstrument

::: labfsm.testing
    options:
      show_root_heading: false
      members: [tree, tree_factory]

## Exporters

::: labfsm.exporters.InfluxLineExporter

::: labfsm.exporters.PrometheusExporter

::: labfsm.exporters.influx_line

## UI layouts

::: labfsm.ui.panels
    options:
      show_root_heading: false
      members: [Row, Col, Big, Value, Input, Toggle, Select, Buttons, Trend, StateBadge, Diagram, Html]
