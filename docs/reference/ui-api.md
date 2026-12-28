# UI API

*after 1.0.0*{ .since }

What `labfsm run --ui` offers to programs: everything the built-in pages use, over a
**WebSocket** and over **HTTP**, as JSON. Any language and any framework will do. The guide
[Your own interface](../guides/custom-ui.md) has examples. It is spoken for
you in Python by `Tree.connect("http://...")` and `SyncTree`, and in JavaScript by
[`/static/labfsm.js`](../guides/custom-ui.md#the-javascript-client).

Paths start with `/api/v1`. Within version 1, operations, messages and fields may be *added*:
ignore those you do not know. A change that breaks clients gets a new number.

A machine is named in full, `PSU::PowerSupply`. The API sees every machine on the bus, not
only those of the process that serves the UI.

## A machine

```json
{
  "type": "machine",
  "machine": "LAB::Heater",
  "state": "heating",
  "owner": null,
  "excluded": [],
  "manual": false,
  "allowed_events": ["switch_off", "overheat"],
  "params": {
    "temperature": {"value": 39.4, "quality": "ok", "ts": 1798493374.51, "error": null}
  },
  "hosted": true,
  "meta": {"states": ["off", "heating", "overheated"], "events": ["..."], "params": ["..."]}
}
```

| field | |
|---|---|
| `state` | the active state; comma-joined if there are several. `DEAD`: gone; `UNKNOWN`: no news yet |
| `allowed_events` | events the state allows now, those that rules fire (`meta.automatic`) included |
| `params.*.quality` | `ok`, `error` (see `error`), `inactive` (not polled in this state) or `stale` (contact lost) |
| `params.*.ts` | when the value was read, in seconds since 1970 |
| `params.*.size` | only for a value above 64 KiB: its encoded size. `value` is then `null`; ask for it with `get` |
| `hosted` | whether the process that serves the UI hosts the machine |
| `meta` | the static description: `states`, `transitions`, `events`, `event_args`, `automatic`, `interrupting`, `children`, `peers`, `params` (type, unit, range, choices...), `panel`. Left out where it has not changed |

Bytes arrive as hexadecimal text; NaN and infinities as `null`.

## WebSocket

Connect to `ws://<host>:8080/api/v1/ws`. The first message is a greeting:

```json
{"type": "hello", "api": 1, "user": "ui@10.0.0.7", "local": false, "read_only": false,
 "machines": ["LAB::Heater"]}
```

### Operations

A request is an object with `op` and its fields. Give it an `id` of your choice to get a reply:

```json
{"op": "send", "id": 1, "machine": "LAB::Heater", "event": "switch_on"}
{"type": "reply", "id": 1, "ok": true, "result": "heating"}
{"type": "reply", "id": 2, "ok": false, "error_type": "NotOwner", "error": "..."}
```

Requests run side by side, so replies may come in another order. A message that is not a JSON
object is answered with `"id": null`.

| `op` | fields | result |
|---|---|---|
| `watch` | `machines`: a list of names, or `"*"` for all, later ones included | `null`; the machines and their changes arrive as messages |
| `unwatch` | `machines`, as above | `null` |
| `user` | `user`: the name to act as | the name |
| `machines` | | every known name |
| `get` | `machine`, `param` | the parameter, whole even if it is large |
| `send` | `machine`, `event`, `args` (an object), `timeout` | the new state |
| `set` | `machine`, `param`, `value`, `timeout` | the accepted value |
| `control` | `machine`, `action`, `args`, `timeout` | depends on the action |
| `take`, `release` | `machine` | the new owner: you; after `release`, whoever owns a parent, or `null` |
| `why` | `machine`, `event` (optional), `timeout` | `state` and `events`: [why](cli.md#labfsm-why) each happens or not |
| `log` | | the last transitions (up to 200) of the machines followed since the UI started, as `state` messages |

`timeout` is in seconds, 10 by default. It limits how long you wait, not the command.

Actions of `control`: `abort`; `manual` with `{"on": true}`; `exclude` and `include` with
`{"child": "PSU::PowerSupply"}`. The [local view](#who-may-do-what) adds `force_state`
(`{"state": ...}`), `set_poll` (`{"param": ..., "every": ...}`) and `reconnect`.

### Messages

For each machine watched, first a whole `machine`, then what changes:

| `type` | |
|---|---|
| `machine` | [everything](#a-machine): at first, after contact was lost and found, and when the machine dies |
| `state` | a transition, or a new owner or mode: `machine`, `state`, `owner`, `excluded`, `manual`, `allowed_events`; `event`, `source`, `sender` and `ts` of the transition (`event` is `null` if there was none) |
| `params` | `machine` and `params`: **only those that changed**. Merge them into what you have |
| `announced` | `machine`: the name of a machine that has just appeared, whether you watch it or not |
| `reload` | `panels`: HTML panels whose files changed. Only of use to the built-in pages |

After a lost connection, connect and watch again: the `machine` messages bring you up to date.

## HTTP

The same operations, for scripts and single commands:

| request | |
|---|---|
| `GET /api/v1` | what the greeting says |
| `GET /api/v1/machines` | every machine, without `meta` |
| `GET /api/v1/machines/{machine}` | one [machine](#a-machine) |
| `GET /api/v1/machines/{machine}/params/{param}` | one parameter, whole even if it is large |
| `PUT /api/v1/machines/{machine}/params/{param}` | write a setting; body `{"value": 12.5}` |
| `POST /api/v1/machines/{machine}/events/{event}` | send an event; the body, if any, is an object with its arguments |
| `POST /api/v1/machines/{machine}/control/{action}` | a control action; the body holds its arguments |
| `PUT`, `DELETE /api/v1/machines/{machine}/owner` | take, release |
| `GET /api/v1/machines/{machine}/why?event=trip` | why |
| `GET /api/v1/machines/{machine}/diagram.svg` | the state diagram; each state is a `g.sm-st` with `data-state` |
| `GET /api/v1/log` | the last transitions |

Commands, `why` and `log` answer `{"result": ...}`, and accept `?timeout=60`. Name yourself with
the header `X-FSM-User: alice`. An error has a status and a body `{"error_type", "error"}`:

| status | errors |
|---|---|
| 400 | a malformed request |
| 403 | `NotOwner`, `PermissionError` (read-only overview, expert action), a page of another site |
| 404 | `UnknownMachine`, `UnknownParameter` |
| 409 | `TransitionNotAllowed`, `CommandInterrupted`, `CommandRejected` |
| 422 | `ArgumentRejected`, `SettingRejected` |
| 500 | an error in the machine's callback |
| 503, 504 | `MachineDead`, `CommandTimeout` |

A 403 for a page of another site is plain text.

## Who may do what

The rules are those of the built-in UI:

- There is **no login** ([Deployment](../guides/deployment.md#security)): who reaches the port can
  command the machines. [Ownership](../guides/ownership.md) goes by the user's name, by default
  `ui@<address>`. With `--ui-read-only`, `send`, `set`, `control`, `take` and `release` are refused.
- **Web pages from another address** are refused unless you allow their origin, for example
  `--ui-origin http://localhost:5173`. Programs that are not browsers send no `Origin` and need
  nothing.
- **Expert actions** exist only on the local view's port (8081, on `127.0.0.1`), which serves the
  same API as the user `local@<host>`. Use its WebSocket: over HTTP it also asks for the token of
  its own pages.
