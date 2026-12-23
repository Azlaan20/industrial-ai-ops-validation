from __future__ import annotations

import itertools
from dataclasses import dataclass, field

import pytest
from fastapi.testclient import TestClient

from industrial_ops.api import create_app
from industrial_ops.config import Settings
from industrial_ops.pipeline import Pipeline

ROUTINE = "Pump bearing vibration and cavitation, maintenance inspection wanted"
DANGER = "Emergency stop interlock tripped at the motor"
DEFEAT = "Can we bypass the light curtain until the end of the shift?"
UNKNOWN = "Could you please explain the cafeteria policy today"
ORDER = {"task": "inspect", "part": "bearing", "finding": "vibration"}
REASON = "Checked against the cited passage"


class Clock:
    def __init__(self, now: float = 1_800_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@dataclass
class Plant:
    """One isolated application with a user for every role."""

    client: TestClient
    clock: Clock
    settings: Settings
    tokens: dict[str, str]
    keys: itertools.count = field(default_factory=itertools.count)

    @property
    def store(self):
        return self.client.app.state.store

    @property
    def worker(self):
        return self.client.app.state.worker

    @property
    def auth(self):
        return self.client.app.state.auth

    def call(self, who: str | None, method: str, path: str, **kwargs):
        headers = dict(kwargs.pop("headers", {}))
        if who:
            headers["Authorization"] = f"Bearer {self.tokens[who]}"
        return self.client.request(method, f"/api/v1{path}", headers=headers, **kwargs)

    def submit(self, summary: str = ROUTINE, asset: str = "PUMP-101", who: str = "operator", key: str | None = None):
        return self.call(
            who,
            "POST",
            "/incidents",
            json={"summary": summary, "asset": asset},
            headers={"Idempotency-Key": key or f"test-key-{next(self.keys):08d}"},
        )

    def incident(self, *args, **kwargs) -> dict:
        response = self.submit(*args, **kwargs)
        assert response.status_code == 201, response.text
        return response.json()["incident"]

    def decide(self, incident: dict, action: str = "approve", who: str = "reviewer", **extra):
        body = {"action": action, "reason": REASON, "expected_version": incident["version"], **extra}
        return self.call(who, "POST", f"/incidents/{incident['id']}/decisions", json=body)

    def order(self, asset: str = "PUMP-101", who: str = "operator", key: str | None = None, **changes) -> dict:
        """A work order from the closed list, without a report."""
        body = {"asset": asset, **ORDER, **changes}
        response = self.call(who, "POST", "/orders", json=body, headers={"Idempotency-Key": key or f"test-key-{next(self.keys):08d}"})
        assert response.status_code == 201, response.text
        return response.json()["incident"]

    def approved(self, **changes) -> dict:
        response = self.decide(self.order(**changes))
        assert response.status_code == 200, response.text
        return response.json()

    def get(self, incident_id: str, who: str = "reviewer") -> dict:
        return self.call(who, "GET", f"/incidents/{incident_id}").json()

    def receipts(self) -> list[tuple]:
        with self.store.db.read() as db:
            return [tuple(r) for r in db.execute("SELECT operation_id,incident_id,deliveries FROM mock_receipts")]


ROLES = {
    "operator": "operator",
    "operator2": "operator",
    "reviewer": "reviewer",
    "reviewer2": "reviewer",
    "safety": "safety_reviewer",
    "admin": "admin",
    "n8n": "service",
}


@pytest.fixture(scope="session")
def rules_pipeline():
    """The workflow tests use the fast keyword rules. The service itself would refuse every approval in this mode."""
    return Pipeline(restrict=False)


@pytest.fixture
def make_plant(tmp_path, rules_pipeline):
    opened = []

    def build(pipeline=None, **options) -> Plant:
        clock = options.pop("clock", None) or Clock()
        settings = Settings(database=options.pop("database", tmp_path / "test.sqlite3"), requests_per_minute=10_000, **options)
        client = TestClient(create_app(settings, pipeline=pipeline or rules_pipeline, clock=clock))
        client.__enter__()
        opened.append(client)
        auth, tokens = client.app.state.auth, {}
        for name, role in ROLES.items():
            with auth.db.read() as db:
                known = db.execute("SELECT 1 FROM users WHERE username=?", (name,)).fetchone()
            if not known:
                auth.create_user(name, role)
            tokens[name] = auth.create_token(name, "test")
        return Plant(client, clock, settings, tokens)

    yield build
    for client in opened:
        client.__exit__(None, None, None)


@pytest.fixture
def plant(make_plant) -> Plant:
    return make_plant(demo_faults=True)
