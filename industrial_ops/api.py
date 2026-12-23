"""REST API and dashboard host. Meant for 127.0.0.1, see SECURITY.md before changing that."""

import hashlib
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import FileResponse, JSONResponse

from . import __version__, orders
from .auth import PERMISSIONS, Auth, Principal
from .config import Settings
from .database import Database
from .embeddings import MODEL_ID, load_if_available
from .errors import DomainError, Forbidden, NotFound, Unauthenticated
from .inference import LlamaServerAdapter
from .pipeline import ENGINE_VERSION, Pipeline
from .policy import FLAGS, POLICY_VERSION
from .store import Store
from .text import normalise
from .web import Guard, install_error_handlers
from .worker import MockReceiver, Worker, WorkerCrash

log = logging.getLogger("industrial_ops.api")

STATIC = Path(__file__).with_name("static")
COOKIE = "iop_session"
IncidentId = Annotated[str, PathParam(pattern=r"^[0-9a-f-]{36}$")]
Category = Literal["maintenance", "quality", "safety", "unknown"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LoginInput(Strict):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


def _printable(value: str) -> str:
    if any(ord(c) < 32 for c in value):
        raise ValueError("control characters are not allowed")
    value = normalise(value)
    if len(value) < 12:
        raise ValueError("at least 12 visible characters are needed")
    return value


class IncidentInput(Strict):
    summary: str = Field(min_length=12, max_length=600, description="Synthetic report text")
    asset: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9._ -]+$")

    _summary = field_validator("summary")(_printable)

    @field_validator("asset")
    @classmethod
    def upper(cls, value: str) -> str:
        return value.upper()


class WorkOrder(Strict):
    """Chosen from the closed list, see GET /reference. There is no field for free text."""

    task: str = Field(max_length=40, pattern=r"^[a-z_]+$")
    part: str = Field(max_length=40, pattern=r"^[a-z_]+$")
    finding: str = Field(max_length=40, pattern=r"^[a-z_]+$")


class OrderInput(WorkOrder):
    asset: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9._ -]+$")


class DecisionInput(Strict):
    action: Literal["approve", "reject", "correct", "order"]
    reason: str = Field(min_length=12, max_length=400)
    expected_version: int = Field(ge=1)
    category: Category | None = None
    asset: str | None = Field(default=None, min_length=2, max_length=64, pattern=r"^[A-Za-z0-9._ -]+$")

    work_order: WorkOrder | None = None

    _reason = field_validator("reason")(_printable)


class RedriveInput(Strict):
    reason: str = Field(min_length=12, max_length=400)


class FaultInput(Strict):
    mode: Literal["none", "fail", "crash_after_receipt"]
    count: int = Field(default=1, ge=0, le=20)


class TraceInput(Strict):
    workflow: str = Field(max_length=80, pattern=r"^[\w .:-]+$")
    execution_id: str = Field(max_length=80, pattern=r"^[\w.:-]+$")
    step: str = Field(max_length=80, pattern=r"^[\w .:-]+$")
    outcome: Literal["ok", "waiting", "error"]
    detail: str = Field(default="", max_length=200)


def create_app(settings: Settings | None = None, *, pipeline: Pipeline | None = None, clock: Callable[[], float] = time.time) -> FastAPI:
    settings = settings or Settings.from_env()
    database = Database(settings.database)
    database.migrate()
    if pipeline is None:
        adapter = LlamaServerAdapter(settings.llm_url, settings.llm_model, settings.llm_timeout) if settings.llm_url else None
        try:
            embedder = None if settings.rules_only else load_if_available()
        except Exception:
            log.exception("the assessment model could not be loaded, starting in restricted mode")
            embedder = None
        pipeline = Pipeline(adapter=adapter, embedder=embedder)
    engine = pipeline
    auth, store = Auth(database, clock), Store(database, clock, gate=engine)
    receiver = MockReceiver(database, clock)
    worker = Worker(store, receiver)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if settings.worker_interval > 0:
            worker.start(settings.worker_interval)
        yield
        worker.stop()

    app = FastAPI(
        title="Industrial AI Operations",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",
        description="Synthetic incident intake, cited assessment, human approval and mock dispatch. No real equipment is connected.",
    )
    app.state.auth, app.state.store, app.state.worker, app.state.pipeline = auth, store, worker, engine
    install_error_handlers(app)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts))
    app.add_middleware(Guard, max_body=settings.max_body_bytes)

    def principal(request: Request, authorization: Annotated[str | None, Header()] = None) -> Principal:
        address = request.client.host if request.client else "unknown"
        if authorization is not None:
            scheme, _, token = authorization.partition(" ")
            if scheme.lower() != "bearer" or not token:
                raise Unauthenticated("Use an Authorization header of the form 'Bearer <token>'.")
            auth.limiter.check(f"bad-token:{address}", 30, 60, record=False)
            try:
                who = auth.by_token(token.strip())
            except Unauthenticated:
                auth.limiter.check(f"bad-token:{address}", 30, 60)
                raise
        elif cookie := request.cookies.get(COOKIE):
            who = auth.by_session(cookie)
            if request.method not in {"GET", "HEAD"}:
                same_origin(request)
                if request.headers.get("x-csrf-token") != who.csrf:
                    raise Forbidden("The security token of this page is missing or out of date. Reload the page.")
        else:
            raise Unauthenticated("Sign in or send an access token.")
        auth.limiter.check(f"user:{who.user_id}", settings.requests_per_minute, 60)
        return who

    def same_origin(request: Request) -> None:
        origin = request.headers.get("origin")
        if origin is not None and urlsplit(origin).netloc != request.headers.get("host"):
            raise Forbidden("Requests from other websites are not accepted.")

    def needs(permission: str) -> Callable[[Principal], Principal]:
        def check(who: Annotated[Principal, Depends(principal)]) -> Principal:
            who.require(permission)
            return who

        return check

    def allow(permission: str) -> Any:
        return Depends(needs(permission))

    # Health and sign-in

    @app.get("/health/live", tags=["health"])
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"])
    def ready() -> Response:
        try:
            pending = database.pending_migrations()
            with database.read() as db:
                db.execute("SELECT 1 FROM users LIMIT 1")
        except Exception:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        body = {
            "status": "ok" if not pending else "migrations_pending",
            "mode": engine.mode,
            "engine_version": ENGINE_VERSION,
            "policy_version": POLICY_VERSION,
            "corpus_version": engine.corpus.version,
            "passages": len(engine.corpus.chunks),
            "background_worker": settings.worker_interval > 0,
            "approvals": "work orders only",
            "orders_from_reports": "blocked, assessment model missing" if engine.restricted else "allowed",
        }
        return JSONResponse(body, status_code=200 if not pending else 503)

    def whoami(who: Principal) -> dict[str, Any]:
        return {"username": who.username, "role": who.role, "permissions": sorted(p for p in PERMISSIONS if who.can(p)), "csrf": who.csrf}

    @app.post("/api/v1/session", tags=["session"])
    def login(body: LoginInput, request: Request, response: Response) -> dict[str, Any]:
        same_origin(request)
        secret, who = auth.login(body.username, body.password, request.client.host if request.client else "unknown")
        # Behind a proxy that ends TLS this service sees plain http. So only a local address goes without Secure.
        secure = request.url.scheme == "https" or request.url.hostname not in {"127.0.0.1", "localhost", "testserver"}
        response.set_cookie(COOKIE, secret, httponly=True, samesite="strict", secure=secure, path="/")
        return whoami(who)

    @app.get("/api/v1/session", tags=["session"])
    def session(who: Annotated[Principal, Depends(principal)]) -> dict[str, Any]:
        return whoami(who)

    @app.delete("/api/v1/session", status_code=204, tags=["session"])
    def logout(request: Request, who: Annotated[Principal, Depends(principal)]) -> Response:
        if who.via == "session":
            auth.logout(request.cookies[COOKIE])
        response = Response(status_code=204)
        response.delete_cookie(COOKIE, path="/")
        return response

    # Incidents

    @app.post("/api/v1/incidents", status_code=201, tags=["incidents"])
    def submit(
        body: IncidentInput,
        response: Response,
        who: Annotated[Principal, allow("incident:submit")],
        idempotency_key: Annotated[str, Header(min_length=12, max_length=128, pattern=r"^[\w.:-]+$")],
    ) -> dict[str, Any]:
        payload_hash = hashlib.sha256(json.dumps(body.model_dump(), sort_keys=True).encode()).hexdigest()
        if earlier := store.replay(who, idempotency_key, payload_hash):
            response.status_code = 200
            return {"incident": earlier, "created": False}
        duplicate = store.find_similar(body.summary, body.asset)
        assessment = engine.assess(body.summary, body.asset, extra_flags=("possible_duplicate",) if duplicate else ())
        incident, created = store.create(
            who,
            key=idempotency_key,
            payload_hash=payload_hash,
            summary=body.summary,
            asset=body.asset,
            channel="workflow" if who.role == "service" else "dashboard" if who.via == "session" else "api",
            assessment=assessment,
            duplicate_of=duplicate,
        )
        response.status_code = 201 if created else 200
        return {"incident": incident, "created": created}

    @app.post("/api/v1/orders", status_code=201, tags=["incidents"])
    def submit_order(
        body: OrderInput,
        response: Response,
        who: Annotated[Principal, allow("incident:submit")],
        idempotency_key: Annotated[str, Header(min_length=12, max_length=128, pattern=r"^[\w.:-]+$")],
    ) -> dict[str, Any]:
        """A work order from the closed list, without a report. Another person has to approve it."""
        order = body.model_dump(exclude={"asset"})
        channel = "workflow" if who.role == "service" else "dashboard" if who.via == "session" else "api"
        found, created = store.create_order(who, key=idempotency_key, order=order, asset=body.asset.upper(), channel=channel)
        response.status_code = 201 if created else 200
        return {"incident": found, "created": created}

    @app.get("/api/v1/incidents", tags=["incidents"])
    def incidents(
        who: Annotated[Principal, allow("incident:read")],
        q: Annotated[str | None, Query(max_length=100)] = None,
        status: Annotated[str | None, Query(max_length=40)] = None,
        category: Category | None = None,
        severity: Annotated[str | None, Query(max_length=20)] = None,
        route: Annotated[str | None, Query(max_length=30)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    ) -> dict[str, Any]:
        return store.search(q=q, status=status, category=category, severity=severity, route=route, limit=limit, offset=offset)

    @app.get("/api/v1/incidents/{incident_id}", tags=["incidents"])
    def incident(incident_id: IncidentId, who: Annotated[Principal, allow("incident:read")]) -> dict[str, Any]:
        found = store.get(incident_id)
        found["you_can_decide"] = (
            who.can("incident:decide")
            and found["submitted_by"] != who.user_id
            and found["status"] == "pending_review"
            and (found["required_role"] != "safety_reviewer" or who.can("incident:decide_safety"))
        )
        return found

    @app.post("/api/v1/incidents/{incident_id}/decisions", tags=["incidents"])
    def decide(incident_id: IncidentId, body: DecisionInput, who: Annotated[Principal, allow("incident:decide")]) -> dict[str, Any]:
        changes = {k: v for k, v in {"category": body.category, "asset": body.asset.upper() if body.asset else None}.items() if v}
        if (body.action == "correct") != bool(changes):
            raise DomainError("A correction needs a new category or equipment tag. Other decisions must not include one.")
        if (body.action == "order") != (body.work_order is not None):
            raise DomainError("This decision needs a work order, and only this one.")
        return store.decide(
            who,
            incident_id,
            action=body.action,
            reason=body.reason,
            expected_version=body.expected_version,
            changes=changes,
            work_order=body.work_order.model_dump() if body.work_order else None,
        )

    @app.post("/api/v1/incidents/{incident_id}/trace", status_code=204, tags=["workflow"])
    def trace(incident_id: IncidentId, body: TraceInput, who: Annotated[Principal, allow("incident:trace")]) -> None:
        store.trace(who, incident_id, body.model_dump())

    @app.get("/api/v1/incidents/{incident_id}/audit", tags=["audit"])
    def incident_audit(incident_id: IncidentId, who: Annotated[Principal, allow("audit:read")]) -> list[dict[str, Any]]:
        return list(reversed(store.audit(incident_id, limit=200)))

    # Operations

    @app.get("/api/v1/audit", tags=["audit"])
    def audit(
        who: Annotated[Principal, allow("audit:read")],
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        before: Annotated[int | None, Query(ge=1)] = None,
    ) -> list[dict[str, Any]]:
        return store.audit(limit=limit, before=before)

    @app.get("/api/v1/audit/verification", tags=["audit"])
    def verify(who: Annotated[Principal, allow("audit:read")]) -> dict[str, Any]:
        return store.verify_audit()

    @app.get("/api/v1/metrics", tags=["operations"])
    def metrics(who: Annotated[Principal, allow("metrics:read")]) -> dict[str, Any]:
        return store.metrics()

    @app.get("/api/v1/jobs", tags=["operations"])
    def jobs(
        who: Annotated[Principal, allow("jobs:read")],
        state: Literal["queued", "leased", "delivered", "dead_letter", "withdrawn"] | None = None,
    ) -> list[dict[str, Any]]:
        return store.jobs(state)

    @app.post("/api/v1/jobs/{job_id}/redrive", tags=["operations"])
    def redrive(job_id: IncidentId, body: RedriveInput, who: Annotated[Principal, allow("jobs:redrive")]) -> dict[str, Any]:
        return store.redrive(who, job_id, body.reason)

    @app.post("/api/v1/worker/tick", tags=["operations"])
    def tick(who: Annotated[Principal, allow("worker:tick")]) -> dict[str, Any]:
        """Process at most one approved job. The caller cannot choose the job or skip its approval."""
        try:
            return {"processed": worker.tick()}
        except WorkerCrash:
            return {"processed": None, "simulated_crash": True}

    @app.put("/api/v1/demo/fault", tags=["operations"])
    def fault(body: FaultInput, who: Annotated[Principal, allow("faults:set")]) -> dict[str, Any]:
        if not settings.demo_faults:
            raise NotFound("Fault simulation is switched off.")
        receiver.set_fault(None if body.mode == "none" else body.mode, body.count)
        return body.model_dump()

    # Reference data

    @app.get("/api/v1/reference", tags=["reference"])
    def reference(who: Annotated[Principal, allow("incident:read")]) -> dict[str, Any]:
        return {
            "assets": engine.register.assets,
            "flags": FLAGS,
            "orders": orders.catalogue(engine.register),
            "mode": engine.mode,
            "restricted": engine.restricted,
            "engine_version": ENGINE_VERSION,
            "embedding_model": MODEL_ID if engine.semantic else None,
            "llm": engine.adapter.name if engine.adapter else None,
            "demo_faults": settings.demo_faults,
        }

    @app.get("/api/v1/documents", tags=["reference"])
    def documents(who: Annotated[Principal, allow("incident:read")]) -> dict[str, Any]:
        return {"version": engine.corpus.version, "documents": engine.corpus.documents, "quarantined": engine.corpus.quarantined}

    @app.get("/api/v1/documents/passages/{chunk_id}", tags=["reference"])
    def passage(chunk_id: Annotated[str, PathParam(max_length=41)], who: Annotated[Principal, allow("incident:read")]) -> dict[str, Any]:
        chunk = engine.corpus.by_id().get(chunk_id)
        if chunk is None:
            raise NotFound("There is no current passage with this ID.")
        return asdict(chunk)

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
