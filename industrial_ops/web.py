"""HTTP plumbing: request limits, security headers, request IDs, error format and JSON logs."""

from __future__ import annotations

import json
import logging
import sqlite3
import time
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .errors import DomainError

log = logging.getLogger("industrial_ops.http")

HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; require-trusted-types-for 'script'; trusted-types 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Permitted-Cross-Domain-Policies": "none",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=(), serial=(), bluetooth=(), hid=()",
    "Cache-Control": "no-store",
}


class JsonFormatter(logging.Formatter):
    """One JSON object per line. Report text, tokens and reasons are never logged."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **getattr(record, "fields", {}),
        }
        if record.exc_info and record.exc_info[0]:
            entry["exception"] = record.exc_info[0].__name__
        return json.dumps(entry)


def error(status: int, code: str, message: str, request_id: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, "request_id": request_id, **extra}}, status_code=status)


class Guard:
    """Pure ASGI middleware, so streamed bodies are counted even without a Content-Length header."""

    def __init__(self, app: ASGIApp, max_body: int):
        self.app, self.max_body = app, max_body

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        started, status = time.perf_counter(), 500

        async def secured(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                extra = {**HEADERS, "X-Request-ID": request_id}
                present = {k.lower() for k, _ in message["headers"]}
                message["headers"] = [
                    *message["headers"],
                    *((k.lower().encode(), v.encode()) for k, v in extra.items() if k.lower().encode() not in present),
                ]
            await send(message)

        try:
            declared = dict(scope["headers"]).get(b"content-length", b"0")
            if not declared.isdigit() or int(declared) > self.max_body:
                await error(413, "payload_too_large", "The request is too large.", request_id)(scope, receive, secured)
                return
            # Bodies are tiny here, so the whole body is read before any application code runs.
            body, more = b"", True
            while more:
                message = await receive()
                if message["type"] == "http.disconnect":
                    status = 499
                    return
                body, more = body + message.get("body", b""), message.get("more_body", False)
                if len(body) > self.max_body:
                    await error(413, "payload_too_large", "The request is too large.", request_id)(scope, receive, secured)
                    return
            replayed = False

            async def replay() -> Message:
                nonlocal replayed
                if replayed:
                    return await receive()
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}

            await self.app(scope, replay, secured)
        finally:
            log.info(
                "request",
                extra={
                    "fields": {
                        "request_id": request_id,
                        "method": scope["method"],
                        "path": scope["path"],
                        "status": status,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    }
                },
            )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain(request: Request, exc: DomainError) -> JSONResponse:
        response = error(exc.status, exc.code, str(exc), request.state.request_id)
        if exc.status == 429:
            response.headers["Retry-After"] = "60"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        # The rejected value is not echoed back.
        fields = [{"field": ".".join(str(p) for p in e["loc"][1:]), "problem": e["msg"]} for e in exc.errors()[:10]]
        return error(422, "invalid_request", "Some fields are not valid.", request.state.request_id, fields=fields)

    @app.exception_handler(HTTPException)
    async def http(request: Request, exc: HTTPException) -> JSONResponse:
        return error(exc.status_code, "http_error", str(exc.detail), request.state.request_id)

    @app.exception_handler(sqlite3.OperationalError)
    async def busy(request: Request, exc: sqlite3.OperationalError) -> JSONResponse:
        """A waiting writer that ran out of time changed nothing, so the caller may simply try again."""
        if "locked" not in str(exc) and "busy" not in str(exc):
            return await unexpected(request, exc)
        log.warning("database busy", extra={"fields": {"request_id": request.state.request_id}})
        response = error(503, "busy", "The database is busy. Nothing was changed, try again in a moment.", request.state.request_id)
        response.headers["Retry-After"] = "2"
        return response

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled error", exc_info=exc, extra={"fields": {"request_id": request.state.request_id}})
        return error(500, "internal_error", "Something went wrong. The request ID helps to find it in the log.", request.state.request_id)
