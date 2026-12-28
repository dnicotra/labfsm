"""The JavaScript client, ``labfsm.js``, and the elements in a page that is not labfsm's."""

from __future__ import annotations

import asyncio
import contextlib
import http.server
import sys
import threading
from collections.abc import AsyncIterator, Iterator
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from labfsm import DomainRuntime, Tree
from labfsm.cli import app
from labfsm.transport import make_transport
from labfsm.transport.memory import MemoryBus
from labfsm.ui.app import UIServers, serve_ui

from .conftest import _free_port
from .helpers import eventually
from .test_ui import base, launch_browser
from .test_ui_api import Oven


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:
        pass


@pytest.fixture
def site(tmp_path: Path) -> Iterator[tuple[Path, str]]:
    """Someone's own web server: its directory and its address."""
    handler = partial(Quiet, directory=str(tmp_path))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield tmp_path, f"http://127.0.0.1:{server.server_address[1]}"
        server.shutdown()


@pytest.fixture
async def runtime() -> AsyncIterator[DomainRuntime]:
    runtime = DomainRuntime(MemoryBus().transport(), [Oven], hb_interval=0.1)
    await runtime.start()
    yield runtime
    await runtime.stop()


async def serve(runtime: DomainRuntime, port: int, origin: str) -> UIServers:
    servers = await serve_ui(runtime, "127.0.0.1", port, _free_port(), allowed_origins=[origin])
    await eventually(lambda: "D::oven" in servers.bridge.names())
    return servers


@contextlib.asynccontextmanager
async def browser_page(url: str) -> AsyncIterator[Any]:
    pw = pytest.importorskip("playwright.async_api")
    async with pw.async_playwright() as p:
        browser = await launch_browser(p)
        page = await browser.new_page()
        page.set_default_timeout(5000)
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        try:
            await page.goto(url)
            yield page
            assert errors == []
        finally:
            await browser.close()


async def test_client_alone(runtime: DomainRuntime, site: tuple[Path, str]) -> None:
    folder, origin = site
    port = _free_port()
    servers = await serve(runtime, port, origin)
    (folder / "index.html").write_text(
        f"""<!doctype html><p id="state"></p><script type="module">
        import {{ connect }} from "{base(servers)}/static/labfsm.js";
        window.lab = connect({{ user: "alice" }});
        window.seen = [];
        window.stop = lab.watch("D::oven", (m, msg) => {{
          state.textContent = m.state;
          seen.push(msg.type);
        }});
        </script>"""
    )
    async with browser_page(origin + "/index.html") as page:

        async def state(text: str) -> None:
            await page.wait_for_function(f"state.textContent === '{text}'")

        await state("off")
        assert await page.evaluate("lab.user") == "alice"
        assert await page.evaluate("customElements.get('sm-value') === undefined")
        assert await page.evaluate("lab.send('D::oven', 'start', {minutes: 2})") == "on"
        await state("on")
        assert await page.evaluate("lab.set('D::oven', 'power', 9)") == 9
        # an update names only what changed; the machine keeps the rest
        await page.wait_for_function("lab.machines.get('D::oven').params.power.value === 9")
        params = await page.evaluate("lab.machines.get('D::oven').params")
        assert params["label"]["value"] == "bake 2"
        assert (await page.evaluate("lab.get('D::oven', 'power')"))["value"] == 9
        refused = "lab.{}.catch((e) => [e.name, e.type])"
        r = await page.evaluate(refused.format("send('D::oven', 'start')"))
        assert r[0] == "FsmError" and r[1] in ("TransitionNotAllowed", "ArgumentRejected")

        # the server goes away: commands are refused, not kept for later
        await servers.stop()
        await page.wait_for_function("!lab.connected")
        r = await page.evaluate(refused.format("send('D::oven', 'stop')"))
        assert r == ["FsmError", "NotConnected"]
        servers = await serve(runtime, port, origin)
        try:
            await page.wait_for_function("lab.connected && lab.user === 'alice'")
            assert await page.evaluate("lab.send('D::oven', 'stop')") == "off"
            await state("off")

            await page.evaluate("stop(); seen.length = 0")
            await page.evaluate("lab.set('D::oven', 'power', 1)")
            await page.evaluate("lab.names()")
            assert await page.evaluate("seen.length + lab.machines.size") == 0
        finally:
            await servers.stop()


async def test_elements_in_a_page_of_another_site(
    runtime: DomainRuntime, site: tuple[Path, str]
) -> None:
    folder, origin = site
    servers = await serve(runtime, _free_port(), origin)
    static = base(servers) + "/static"
    (folder / "index.html").write_text(
        f"""<!doctype html><link rel="stylesheet" href="{static}/fsm.css">
        <sm-value param="D::oven.power"></sm-value>
        <sm-diagram machine="D::oven"></sm-diagram>
        <my-power></my-power>
        <script type="module">
        import {{ SmElement }} from "{static}/elements.js";
        customElements.define("my-power", class extends SmElement {{
          setup() {{
            this.watch("D::oven", (m) => {{ this.textContent = `P=${{m.params.power.value}}`; }});
          }}
        }});
        </script>"""
    )
    try:
        async with browser_page(origin + "/index.html") as page:
            await page.wait_for_function("document.querySelector('my-power').textContent === 'P=5'")
            assert await page.locator("sm-value .sm-v").inner_text() == "5"
            await page.locator("sm-diagram g.sm-st.active").wait_for()
    finally:
        await servers.stop()


async def test_modules_are_served_as_javascript(runtime: DomainRuntime) -> None:
    servers = await serve(runtime, _free_port(), "http://x")
    try:
        async with httpx.AsyncClient(base_url=base(servers)) as http:
            for name in ("labfsm.js", "elements.js", "pages.js"):
                r = await http.get(f"/static/{name}")
                assert r.headers["content-type"].startswith("text/javascript")
                assert r.headers["cache-control"] == "no-cache"
    finally:
        await servers.stop()


# -- a site of one's own as the home page -----------------------------------------------------


async def test_ui_dir(runtime: DomainRuntime, tmp_path: Path) -> None:
    site = tmp_path / "site"
    for path, text in {
        "index.html": "my home",
        "help/index.html": "my help",
        "static/main.js": "// mine",
        "static/fsm.css": "mine, hidden by labfsm's",
        ".env": "secret",
        ".git/config": "secret",
    }.items():
        (site / path).parent.mkdir(parents=True, exist_ok=True)
        (site / path).write_text(text)
    (tmp_path / "outside.txt").write_text("secret")
    servers = await serve_ui(runtime, "127.0.0.1", _free_port(), _free_port(), ui_dir=site)
    try:
        await eventually(lambda: "D::oven" in servers.bridge.names())
        async with httpx.AsyncClient(base_url=base(servers), follow_redirects=True) as http:

            async def text(path: str) -> str:
                return (await http.get(path)).text

            assert await text("/") == "my home"
            assert await text("/help") == "my help"
            assert await text("/static/main.js") == "// mine"
            assert "mine" not in await text("/static/fsm.css")
            for path in ("/nothing", "/.env", "/.git/config", "/%2e%2e/outside.txt", "/static/.x"):
                assert (await http.get(path)).status_code == 404
            # the built-in pages and the API keep their places
            assert "D::oven" in await text("/tree")
            assert "sm-machine" in await text("/m/D::oven")
            assert (await http.get("/api/v1")).json()["machines"] == ["D::oven"]
        async with httpx.AsyncClient() as http:  # the local view is not replaced
            r = await http.get(base(servers, local=True) + "/local")
            assert "LOCAL EXPERT VIEW" in r.text
    finally:
        await servers.stop()


async def test_ui_dir_needs_a_home_page(runtime: DomainRuntime, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"no index\.html"):
        await serve_ui(runtime, port=_free_port(), local_port=_free_port(), ui_dir=tmp_path)


async def test_example_from_scratch_served_for_a_tree() -> None:
    """The example's page, from a UI server that hosts no machine."""
    async with Tree.local(Oven, hb_interval=0.1) as tree:
        example = Path(__file__).parent.parent / "examples" / "custom_ui"
        servers = await serve_ui(tree, "127.0.0.1", _free_port(), ui_dir=example)
        try:
            assert servers.local is None
            async with browser_page(base(servers) + "/") as page:
                card = page.locator("article")
                await card.locator("button", has_text="start").click()
                await page.wait_for_function("message.textContent.includes('minutes')")
                await (await tree.get("D::oven")).send("start", minutes=1)
                await card.locator("button", has_text="stop").click()
                await page.wait_for_function(
                    "document.querySelector('.state').textContent === 'off'"
                )
                assert "power" in await card.inner_text()
        finally:
            await servers.stop()


@pytest.mark.nats
async def test_ui_command(nats_server: Any) -> None:
    runtime = DomainRuntime(make_transport(nats_server.url), [Oven], hb_interval=0.1)
    await runtime.start()
    port = _free_port()
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "labfsm.cli", "ui", "--bus", nats_server.url,
        "--ui-port", str(port), "--ui-host", "127.0.0.1",
        stderr=asyncio.subprocess.PIPE,
    )  # fmt: skip
    try:
        async with Tree.connect(f"http://127.0.0.1:{port}", initial_connect_timeout=20) as tree:
            async for change in tree.watch("D::oven"):
                if change.kind == "snapshot":
                    break
            assert await (await tree.get("D::oven")).send("start", minutes=1) == "on"
    finally:
        proc.terminate()
        await proc.communicate()
        await runtime.stop()
    if sys.platform != "win32":
        assert proc.returncode == 0


@pytest.mark.parametrize("bus", ["memory://", "http://127.0.0.1:8080"])
def test_ui_command_needs_a_shared_bus(bus: str) -> None:
    result = CliRunner().invoke(app, ["ui", "--bus", bus])
    assert result.exit_code == 2


def test_cli_ui_dir_needs_a_home_page(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["ui", "--ui-dir", str(tmp_path)])
    assert result.exit_code == 2
