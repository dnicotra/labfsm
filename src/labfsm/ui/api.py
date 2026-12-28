"""The public API of the UI server, version 1: ``/api/v1`` (decision D27).

Everything a user interface needs, for clients in any language: a WebSocket that streams the
machines' changes and takes commands, and the same operations over HTTP for scripts. The
built-in pages use it too. ``docs/reference/ui-api.md`` is its specification: what it
promises only changes with the version in the path.

The operations themselves are in :meth:`labfsm.ui.app.UIBridge.operate`; this module maps
them to HTTP.
"""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request, WebSocket
from fastapi.responses import JSONResponse, Response
from statemachine.exceptions import StateMachineError

from ..errors import (
    ArgumentRejected,
    CommandInterrupted,
    CommandRejected,
    CommandTimeout,
    MachineDead,
    NotOwner,
    SettingRejected,
    UnknownMachine,
)
from .diagram import render_svg

if TYPE_CHECKING:
    from ..proxies import RemoteMachine
    from .app import UIBridge

__all__ = ["API_PREFIX", "API_VERSION", "USER_HEADER", "api_router", "error_json"]

API_VERSION = 1
API_PREFIX = f"/api/v{API_VERSION}"
USER_HEADER = "X-FSM-User"
"""HTTP header naming the user a request acts as."""

_STATUS: list[tuple[type[Exception] | tuple[type[Exception], ...], int]] = [
    (UnknownMachine, 404),
    ((NotOwner, PermissionError), 403),
    ((SettingRejected, ArgumentRejected), 422),
    ((CommandRejected, CommandInterrupted, StateMachineError), 409),
    (MachineDead, 503),
    ((CommandTimeout, TimeoutError), 504),
    ((ValueError, TypeError, KeyError), 400),
]
"""HTTP status of each error; the first match counts."""


def error_json(err: Exception) -> dict[str, str]:
    """An error as clients see it: ``error_type`` and ``error``.

    Args:
        err: The exception.
    """
    # str() of a KeyError, which UnknownMachine is, is the repr of its message
    text = str(err.args[0]) if isinstance(err, KeyError) and err.args else str(err)
    return {"error_type": type(err).__name__, "error": text}


def api_router(bridge: UIBridge, *, local: bool) -> APIRouter:
    """The routes of the API.

    Args:
        bridge: The bridge that carries out the operations.
        local: Whether they belong to the local expert view.
    """
    from .app import MAX_USER, param_json, to_json

    router = APIRouter(prefix=API_PREFIX)

    def user_of(request: Request) -> str:
        if local:
            return bridge.local_user
        given = request.headers.get(USER_HEADER, "").strip()
        return given[:MAX_USER] or bridge.default_user(request.client)

    def failure(op: str, err: Exception) -> JSONResponse:
        bridge.log_unexpected(op, err)
        status = next((code for types, code in _STATUS if isinstance(err, types)), 500)
        return JSONResponse(error_json(err), status)

    async def body_of(request: Request) -> dict[str, Any]:
        raw = await request.body()
        body = json.loads(raw) if raw.strip() else {}
        if not isinstance(body, dict):
            raise ValueError("the body must be a JSON object")
        return body

    async def run(request: Request, op: str, **fields: Any) -> JSONResponse:
        try:
            msg = {**fields, "timeout": request.query_params.get("timeout")}
            result = await bridge.operate(op, msg, user=user_of(request), local=local)
        except Exception as err:
            return failure(op, err)
        return JSONResponse({"result": to_json(result)})

    async def tracked(name: str) -> RemoteMachine:
        if name not in bridge.names():
            raise UnknownMachine(f"unknown machine {name}")
        remote = bridge.directory.get(name)
        await remote.wait_ready(2.0)
        return remote

    @router.websocket("/ws")
    async def ws(websocket: WebSocket) -> None:
        await bridge.handle(websocket, local)

    @router.get("")
    async def info(request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "api": API_VERSION,
                "user": user_of(request),
                "local": local,
                "read_only": bridge.read_only and not local,
                "machines": bridge.names(),
            }
        )

    @router.get("/log")
    async def transitions(request: Request) -> JSONResponse:
        return await run(request, "log")

    @router.get("/machines")
    async def machines() -> JSONResponse:
        remotes = await asyncio.gather(*(tracked(name) for name in bridge.names()))
        return JSONResponse([bridge.machine_msg(r, with_meta=False) for r in remotes])

    @router.get("/machines/{name}")
    async def machine(name: str) -> JSONResponse:
        try:
            return JSONResponse(bridge.machine_msg(await tracked(name)))
        except UnknownMachine as err:
            return failure("machine", err)

    @router.get("/machines/{name}/diagram.svg")
    async def diagram(name: str) -> Response:
        try:
            remote = await tracked(name)
        except UnknownMachine as err:
            return failure("diagram", err)
        if remote.meta is None:
            return failure("diagram", MachineDead(f"{name} has not described itself yet"))
        return Response(render_svg(remote.meta), media_type="image/svg+xml")

    @router.get("/machines/{name}/params/{param}")
    async def get_param(name: str, param: str) -> Response:
        try:
            remote = await tracked(name)
        except UnknownMachine as err:
            return failure("param", err)
        value = remote.params.get(param)
        if value is None:
            return JSONResponse(
                {"error_type": "UnknownParameter", "error": f"{name} has no parameter {param}"},
                404,
            )
        # it may be large: keep the event loop free
        body = await asyncio.to_thread(lambda: json.dumps(param_json(value, full=True)))
        return Response(body, media_type="application/json")

    @router.put("/machines/{name}/params/{param}")
    async def set_param(request: Request, name: str, param: str) -> JSONResponse:
        try:
            body = await body_of(request)
        except ValueError as err:
            return failure("set", err)
        given = {"value": body["value"]} if "value" in body else {}
        return await run(request, "set", machine=name, param=param, **given)

    @router.post("/machines/{name}/events/{event}")
    async def send_event(request: Request, name: str, event: str) -> JSONResponse:
        try:
            args = await body_of(request)
        except ValueError as err:
            return failure("send", err)
        return await run(request, "send", machine=name, event=event, args=args)

    @router.post("/machines/{name}/control/{action}")
    async def control(request: Request, name: str, action: str) -> JSONResponse:
        try:
            args = await body_of(request)
        except ValueError as err:
            return failure("control", err)
        return await run(request, "control", machine=name, action=action, args=args)

    @router.get("/machines/{name}/why")
    async def why(request: Request, name: str, event: str | None = None) -> JSONResponse:
        return await run(request, "why", machine=name, event=event)

    @router.put("/machines/{name}/owner")
    async def take(request: Request, name: str) -> JSONResponse:
        return await run(request, "take", machine=name)

    @router.delete("/machines/{name}/owner")
    async def release(request: Request, name: str) -> JSONResponse:
        return await run(request, "release", machine=name)

    return router
