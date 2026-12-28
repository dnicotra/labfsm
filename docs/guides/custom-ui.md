# Your own interface

*after 1.0.0*{ .since }

The built-in UI is one way to operate the machines. When it does not fit, write your own, with
the tools you like: the built-in pages have no privileges, they use the same public API.

| you want | use |
|---|---|
| to rearrange or restyle the built-in pages | [panels](panels.md) |
| a web page or app of your own | the [JavaScript client](#a-web-page), or the [WebSocket](../reference/ui-api.md#websocket) itself |
| a script, a cron job, another program | [HTTP](#from-a-script) |
| a desktop window, a terminal, a dashboard, a notebook in Python | [`Tree` or `SyncTree`](#in-python) |

## A web page

labfsm serves a small JavaScript module, `/static/labfsm.js`, that speaks the API and shows
nothing: no elements, no styles. A page of your own can start from this:

```html title="my-ui/index.html"
<!doctype html>
<h1 id="state">...</h1>
<p><span id="temp"></span> °C</p>
<button id="on">heat</button> <span id="error"></span>
<script type="module">
  import { connect } from "/static/labfsm.js";

  const HEATER = "LAB::Heater";
  const $ = (id) => document.getElementById(id);
  const fsm = connect();

  fsm.watch(HEATER, (m) => {
    $("state").textContent = m.state;
    $("on").disabled = !m.allowed_events.includes("switch_on");
    $("temp").textContent = m.params.temperature.value;
  });
  $("on").onclick = async () => {
    try {
      await fsm.send(HEATER, "switch_on");
      $("error").textContent = "";
    } catch (e) {
      $("error").textContent = `${e.type}: ${e.message}`;
    }
  };
</script>
```

```console
$ labfsm run examples/hello/heater.py --ui-dir my-ui
```

`--ui-dir` serves a directory as the **home page**, <http://localhost:8080>. It can hold a whole site,
such as the output of a build tool. The built-in pages stay at `/tree` and `/m/<machine>`; the paths
`/api`, `/static`, `/panels`, `/tree`, `/m`, `/p` and `/fragment` are labfsm's (your own files under
`static/` are served too, unless labfsm has one of the same name). Files whose name starts with a dot
are not served.

A complete example is [A user interface from scratch](../examples/custom_ui.md).

### The JavaScript client

`connect({ url, user })` returns a client that reconnects by itself. Without `url` it goes to the
server the module was loaded from.

| | |
|---|---|
| `watch(name, fn)` | calls `fn(machine)` now and at every change; `"*"` for all machines. Returns a function that ends it |
| `send(machine, event, args)` | sends an event; resolves to the new state |
| `set(machine, param, value)` | writes a setting; resolves to the accepted value |
| `get(machine, param)` | one parameter, whole even if it is large |
| `control`, `take`, `release`, `why`, `log`, `names`, `setUser` | the other [operations](../reference/ui-api.md#operations) |
| `on("open" \| "close", fn)` | the connection came or went; `connected` says which |
| `machines`, `user`, `readOnly` | the machines watched, by name; your name; whether commands are refused |

A machine is the object described in the [reference](../reference/ui-api.md#a-machine). It is a new
object after every change, which suits React and similar libraries. A refused request rejects with an
error whose `type` is `NotOwner`, `TransitionNotAllowed`... While the connection is lost, machines
keep their last state, and requests are refused with `NotConnected` rather than sent later: show
that with `on("close", ...)`.

### Some of labfsm's elements

The [`<sm-*>` elements](panels.md#the-elements) are a separate module on top of that client. Take
those you like into your page:

```html
<link rel="stylesheet" href="/static/fsm.css">
<script type="module" src="/static/elements.js"></script>

<sm-value param="LAB::Heater.temperature"></sm-value>
<sm-trend params="LAB::Heater.temperature" span="10m"></sm-trend>
```

And make more, in your page or in a panel. `SmElement` ends what it watches when the element is
removed:

```html
<script type="module">
  import { SmElement } from "/static/elements.js";

  customElements.define("my-lamp", class extends SmElement {
    setup() {
      this.watch(this.getAttribute("machine"), (m) => {
        this.textContent = m.state === "heating" ? "🔴" : "⚪";
      });
    }
  });
</script>
<my-lamp machine="LAB::Heater"></my-lamp>
```

`elements.js` also exports the connection its elements share, `fsm`.

### A process for the interface alone

With the machines on a [NATS bus](../getting-started/distributed.md), `labfsm ui` serves the interface
and the API without hosting any machine. You can restart it, or run several, while the machines go on:

```console
$ labfsm ui --bus nats://pc-a:4222 --ui-dir my-ui
```

It has no [local expert view](panels.md#the-local-expert-view), which belongs to the process that runs
the machines.

### An app with its own server

An app in development, with React or Vue for example, has another address. labfsm refuses pages from
elsewhere unless you name them:

```console
$ labfsm run lab.py --ui --ui-origin http://localhost:5173
```

Then import `http://labpc:8080/static/labfsm.js`, or copy the file into your project and give the
address: `connect({ url: "http://labpc:8080" })`.

## From a script

```console
$ curl -X POST http://labpc:8080/api/v1/machines/LAB::Heater/events/switch_on
{"result":"heating"}
$ curl -X PUT http://labpc:8080/api/v1/machines/LAB::Heater/params/target \
    -H 'Content-Type: application/json' -d '{"value": 55}'
{"result":55.0}
$ curl http://labpc:8080/api/v1/machines/LAB::Heater/params/temperature
{"value": 54.8, "quality": "ok", "ts": 1798493374.51, "error": null}
```

## In Python

You need not speak the API yourself. `Tree.connect` takes the address of the UI server, and gives
the same [handles](../reference/api.md) as inside the lab's own programs (`pip install
"labfsm[client]"`):

```python
import asyncio
from labfsm import Tree

async def main() -> None:
    async with Tree.connect("http://labpc:8080") as tree:
        async for change in tree.watch("LAB::*"):
            if change.kind == "params":
                for name, p in change.params.items():
                    print(f"{change.machine}.{name} = {p.value} ({p.quality})")
            else:
                print(change.machine, change.state)

asyncio.run(main())
```

`watch()` follows the machines, those that start later included. `await tree.get("LAB::Heater")`
gives a handle to send commands. After a lost connection the machines are `DEAD`, until the tree
has reconnected by itself.

**Or over NATS.** The same code runs with `Tree.connect("nats://pc-a:4222")`:

| | `http://labpc:8080` | `nats://pc-a:4222` |
|---|---|---|
| needs | a `labfsm run --ui`, with any bus | a NATS server |
| `labfsm take` | no (take from Python or the UI) | yes |
| goes by the UI's rules (`--ui-read-only`, no expert actions) | yes | no |
| `bytes` values | arrive as hexadecimal text | arrive as `bytes` |
| ownership ends | on `release` or `close()`; after a crash someone must release it by hand | by itself, soon after the program stops |
| can host machines | no | yes |

The [command line](../reference/cli.md) takes both, too: `labfsm tree --bus http://labpc:8080`.

### Without `asyncio`

Scripts, Streamlit, Qt and notebooks are easier with `SyncTree`: the same tree, with plain calls.
Reading a state or a value is immediate; sending a command waits for the reply.

```python
from labfsm import SyncTree

with SyncTree.connect("http://labpc:8080") as tree:
    heater = tree.get("LAB::Heater")
    heater.params["target"].set(55)
    heater.send("switch_on")
    print(heater.state, heater.params["temperature"].value)
```

### Example: Streamlit

```python title="heater_app.py"
import streamlit as st

from labfsm import SyncTree


@st.cache_resource  # one connection, shared by every page
def lab() -> SyncTree:
    return SyncTree.connect("http://labpc:8080")


heater = lab().get("LAB::Heater")


@st.fragment(run_every=1)  # redraw every second
def panel() -> None:
    st.metric(heater.state, f"{heater.params['temperature'].value} °C")
    for event in ("switch_on", "switch_off", "reset"):
        allowed = event in heater.allowed_events
        st.button(event, disabled=not allowed, on_click=heater.send, args=(event,))


panel()
```

```console
$ streamlit run heater_app.py
```

Everybody who opens this app acts as the same user, the one of its connection.

### Example: Textual, in a terminal

Textual runs on `asyncio`, so it uses `Tree` directly:

```python title="heater_tui.py"
from textual import work
from textual.app import App, ComposeResult
from textual.widgets import Button, Static

from labfsm import Tree


class HeaterApp(App[None]):
    def compose(self) -> ComposeResult:
        yield Static("connecting...", id="status")
        yield Button("heat", id="switch_on")
        yield Button("stop", id="switch_off")

    def on_mount(self) -> None:
        self.follow()

    @work
    async def follow(self) -> None:
        async with Tree.connect("http://labpc:8080") as tree:
            self.heater = await tree.get("LAB::Heater")
            async for _ in tree.watch("LAB::Heater"):
                t = self.heater.params["temperature"].value
                self.query_one("#status", Static).update(f"{self.heater.state}: {t} °C")
                for button in self.query(Button):
                    button.disabled = button.id not in self.heater.allowed_events

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        await self.heater.send(event.button.id)


HeaterApp().run()
```
