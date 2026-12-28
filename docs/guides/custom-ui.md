# Your own interface

The built-in UI is one way to operate the machines. When it does not fit, write your own, with
the tools you like: the built-in pages have no privileges, they use the same public API.

| you want | use |
|---|---|
| to rearrange or restyle the built-in pages | [panels](panels.md) |
| a web page or app of your own | the [WebSocket](#a-web-page) |
| a script, a cron job, another program | [HTTP](#from-a-script) |
| a desktop window, a terminal, a notebook in Python | [`Tree`](#in-python) |

## A web page

Every file in the panels directory is served as it is under `/panels/`, so a page of your own
needs no server. This one uses nothing of labfsm's but the API:

```html title="panels/mine/index.html"
<!doctype html>
<h1 id="state">...</h1>
<p><span id="temp"></span> °C</p>
<button id="on">heat</button> <span id="error"></span>
<script>
  const HEATER = "LAB::Heater";
  const $ = (id) => document.getElementById(id);
  const ws = new WebSocket(`ws://${location.host}/api/v1/ws`);
  const request = (msg) => ws.send(JSON.stringify(msg));

  ws.onopen = () => request({ op: "watch", machines: [HEATER] });
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.type === "reply") $("error").textContent = m.ok ? "" : m.error;
    if (m.state) {
      $("state").textContent = m.state;
      $("on").disabled = !m.allowed_events.includes("switch_on");
    }
    if (m.params?.temperature) $("temp").textContent = m.params.temperature.value;
  };
  $("on").onclick = () => request({ op: "send", id: 1, machine: HEATER, event: "switch_on" });
</script>
```

```console
$ labfsm run examples/hello/heater.py --ui --panels panels
```

Open <http://localhost:8080/panels/mine/index.html>. All operations and messages are in the
[reference](../reference/ui-api.md).

**An app with its own server**, such as React or Vue in development, has another address, and
labfsm refuses pages from elsewhere unless you name them:

```console
$ labfsm run lab.py --ui --ui-origin http://localhost:5173
```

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

A Python program needs no UI server: it joins the bus itself, with
[`Tree.connect`](../getting-started/distributed.md). `watch()` follows the machines, those that
start later included, and handles send commands:

```python
import asyncio
from labfsm import Tree

async def main() -> None:
    async with Tree.connect("nats://pc-a:4222") as tree:
        async for change in tree.watch("LAB::*"):
            if change.kind == "params":
                for name, p in change.params.items():
                    print(f"{change.machine}.{name} = {p.value} ({p.quality})")
            else:
                print(change.machine, change.state)

asyncio.run(main())
```

This fits any toolkit that runs on `asyncio`. Without NATS (`labfsm run` with the in-memory bus)
other processes cannot join: use the API above, or start your interface in the process that hosts
the machines, with `Tree.local(...)`.
