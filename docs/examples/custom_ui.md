# A user interface from scratch

A web page that is not labfsm's: a card for every machine, with its state, its numbers and a button
for each event it allows. It knows nothing of the machines beforehand, so it works with any of the
other examples.
[`examples/custom_ui`](https://github.com/dnicotra/labfsm/tree/main/examples/custom_ui)

![The lab in a page of its own](../assets/screenshots/custom-ui.png){ .screenshot }

**Shows:** `--ui-dir`, the [JavaScript client](../guides/custom-ui.md#the-javascript-client), building
a page from the machines' descriptions (`meta`), errors and a lost connection.

## Run it

```console
$ labfsm run examples/crate/crate.py --ui-dir examples/custom_ui
```

Open <http://localhost:8080>. The built-in pages are still at `/tree`.

With the machines on a [NATS bus](../getting-started/distributed.md), the interface can have a process
of its own, which you can restart while they run:

```console
$ labfsm ui --bus nats://127.0.0.1:4222 --ui-dir examples/custom_ui
```

## The code

```js title="app.js"
--8<-- "examples/custom_ui/app.js"
```

```html title="index.html"
--8<-- "examples/custom_ui/index.html"
```

## Things to try

- Ask for the [arguments](../guides/arguments.md) of an event: `m.meta.event_args[event]` lists them, and
  `fsm.send(machine, event, args)` sends them.
- Show who owns each machine (`m.owner`), with a button that calls `fsm.take(machine)`.
- Add a trend with `<sm-trend>` from [`elements.js`](../guides/custom-ui.md#some-of-labfsms-elements).
