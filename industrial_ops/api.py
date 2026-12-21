"""Local-first API. Explicitly not production identity/authorization infrastructure."""
from __future__ import annotations

from contextlib import asynccontextmanager
import hashlib
import hmac
import json
import os
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

from .engine import load_manuals, triage
from .store import Store


class TicketInput(BaseModel):
    summary: str = Field(min_length=12, max_length=600)
    asset: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9._ -]+$")

    @field_validator("summary")
    @classmethod
    def no_control_characters(cls, value: str) -> str:
        if any(ord(c) < 32 for c in value):
            raise ValueError("control characters not allowed")
        return value.strip()


class ReviewInput(BaseModel):
    decision: Literal["approve", "reject"]
    reason: str = Field(min_length=12, max_length=400)


def create_app(db_path: str | Path | None = None, manuals_path: str | Path | None = None) -> FastAPI:
    store = Store(db_path or os.environ.get("INDUSTRIAL_OPS_DB", "./data/industrial_ops.sqlite3"))
    manuals = load_manuals(manuals_path)
    app = FastAPI(title="Industrial AI Ops Validation — Synthetic Demo", version="0.1.0")
    app.state.store = store

    def authenticate(expected_var: str, provided: str | None) -> None:
        expected = os.environ.get(expected_var, "")
        if len(expected) < 20:
            raise HTTPException(503, f"{expected_var} not configured")
        if not provided or not hmac.compare_digest(provided, expected):
            raise HTTPException(401, "Invalid credentials")

    def writer(x_api_key: Annotated[str | None, Header()] = None) -> None:
        authenticate("INDUSTRIAL_OPS_WRITE_KEY", x_api_key)

    def reviewer(x_reviewer_key: Annotated[str | None, Header()] = None) -> None:
        authenticate("INDUSTRIAL_OPS_REVIEWER_KEY", x_reviewer_key)

    @app.get("/health")
    def health():
        return {"status": "ok", "mode": "local_deterministic_no_llm", "manual_count": len(manuals)}

    @app.get("/")
    def index():
        return FileResponse(Path(__file__).with_name("index.html"))

    @app.get("/api/manuals")
    def list_manuals():
        return [{"source_id": m["id"], "title": m["title"], "section": m["section"]} for m in manuals]

    @app.post("/api/tickets", status_code=201, dependencies=[Depends(writer)])
    def submit(payload: TicketInput, idempotency_key: Annotated[str | None, Header()] = None):
        if not idempotency_key or len(idempotency_key) > 128 or len(idempotency_key) < 12:
            raise HTTPException(400, "Idempotency-Key must have 12–128 characters")
        body = payload.model_dump()
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        result = triage(payload.summary, manuals)
        try:
            record, created = store.create(key=idempotency_key, payload_hash=digest, summary=payload.summary, asset=payload.asset, result=result)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"ticket": record, "created": created}

    @app.get("/api/tickets", dependencies=[Depends(writer)])
    def tickets(status: str | None = Query(None, max_length=40)):
        return store.list(status=status)

    @app.get("/api/tickets/{ticket_id}", dependencies=[Depends(writer)])
    def ticket(ticket_id: str):
        record = store.get(ticket_id)
        if not record:
            raise HTTPException(404, "Ticket not found")
        return record

    @app.post("/api/tickets/{ticket_id}/review", dependencies=[Depends(reviewer)])
    def review(ticket_id: str, payload: ReviewInput):
        try:
            row = store.review(ticket_id, payload.decision == "approve", "local_reviewer", payload.reason)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        if not row:
            raise HTTPException(404, "Ticket not found")
        return row

    @app.post("/api/mock-worker/process", dependencies=[Depends(reviewer)])
    def mock_process(simulate_failure: bool = False):
        return store.process_outbox(simulate_failure=simulate_failure)

    @app.get("/api/audit", dependencies=[Depends(reviewer)])
    def audit(ticket_id: str | None = None):
        return store.audit(ticket_id)

    @app.get("/api/outbox", dependencies=[Depends(reviewer)])
    def outbox():
        return store.outbox()

    return app


app = create_app()
