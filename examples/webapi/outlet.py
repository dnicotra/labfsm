"""A device with a web API that people also use by hand: a switched mains outlet with a
button on the front. The machine commands it, and follows it when somebody presses the button.

The same shape fits any program with an HTTP interface. It runs against a small web server
in this process. Run it:

    python examples/webapi/outlet.py
    labfsm run examples/webapi/outlet.py --ui
"""

from __future__ import annotations

import asyncio
import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from statemachine import State

from labfsm import DistributedStateMachine, Monitored, RemoteError, Tree, reads


class SimulatedOutlet:
    """The device: ``GET /status`` and ``POST /output {"on": true}``."""

    def __init__(self) -> None:
        self.on = self.breaker_open = False
        self.unplugged = False
        device = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.answer(200, {"on": device.on, "power_W": 42.0 if device.on else 0.0})

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if body["on"] and device.breaker_open:
                    self.answer(409, {"error": "the breaker is open: reset it on the device"})
                    return
                device.on = body["on"]
                self.answer(200, {"on": device.on})

            def answer(self, code: int, reply: dict[str, Any]) -> None:
                if device.unplugged:
                    self.close_connection = True
                    return  # hang up without a word
                data = json.dumps(reply).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"


SIMULATOR = SimulatedOutlet()


# --8<-- [start:client]
class Refused(Exception):
    """The device answered, and the answer is no."""


class WebApi:
    """JSON over HTTP with the standard library. Blocking: labfsm calls it in a thread."""

    def __init__(self, url: str) -> None:
        self.url = url
        # an instrument on the lab's network is not behind the office's web proxy
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        """GET ``path``, or POST ``body`` to it."""
        request = urllib.request.Request(
            self.url + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with self.opener.open(request, timeout=2.0) as reply:  # never without a timeout
                answer: dict[str, Any] = json.load(reply)
                return answer
        except urllib.error.HTTPError as err:
            # say why, in the device's words: they reach whoever sent the command
            raise Refused(f"{err.code}: {err.read().decode(errors='replace')}") from None


# --8<-- [end:client]
# --8<-- [start:machine]
class Outlet(DistributedStateMachine, domain="POWER", name="pump"):
    """Follows the device: the button on its front works as well as ours."""

    off = State(initial=True)
    on = State()
    offline = State()

    switch_on = off.to(on)
    switch_off = on.to(off)

    output = Monitored(bool)
    power = Monitored(float, unit="W")

    # Somebody else switched it, or it was already on when this program started. With
    # `interrupt=False` these wait for our own command to end: it changes `output` too.
    found_on = (off.to(on) | offline.to(on)).when(output.equals(True), interrupt=False)
    found_off = (on.to(off) | offline.to(off)).when(output.equals(False), interrupt=False)
    lost = (off.to(offline) | on.to(offline)).when(output.unreliable())

    def __init__(self, url: str = "sim") -> None:
        self.api = WebApi(SIMULATOR.url if url == "sim" else url)
        super().__init__()

    @reads(output, power, every=0.2)
    def read_status(self) -> tuple[bool, float]:
        status = self.api.call("/status")
        return status["on"], status["power_W"]

    # Commands go in the callbacks of *our* events, not in `on_enter_on()`: that one would
    # also run when we only follow the device, and send it what it has just done.
    def on_switch_on(self) -> None:
        self._switch(True)

    def on_switch_off(self) -> None:
        self._switch(False)

    def _switch(self, on: bool) -> None:
        # Keep the answer: until the next poll `output` would still have its old value, and
        # `found_off` would switch the machine straight back.
        self.output = self.api.call("/output", {"on": on})["on"]


# --8<-- [end:machine]
MACHINES = [Outlet]


# --8<-- [start:session]
async def main() -> None:
    async with Tree.local(Outlet, hb_interval=0.2) as tree:
        pump = await tree.get("POWER::pump")
        await pump.wait_param("output", lambda v: v is False)
        print("switch_on ->", await pump.send("switch_on"))
        print(f"it draws {await pump.wait_param('power', lambda v: v > 0)} W")

        SIMULATOR.on = False
        await pump.wait_for("off")
        print("somebody pressed the button -> off")

        SIMULATOR.breaker_open = True
        try:
            await pump.send("switch_on")
        except RemoteError as err:
            print(err)
        print("state:", pump.state)

        SIMULATOR.unplugged = True
        await pump.wait_for("offline")
        print("unplugged -> offline")
        SIMULATOR.unplugged = False
        await pump.wait_for("off")
        print("plugged in again -> off")


# --8<-- [end:session]
if __name__ == "__main__":
    asyncio.run(main())
