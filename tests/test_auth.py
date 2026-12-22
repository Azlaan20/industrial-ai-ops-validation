"""Identity, sessions and the authorisation matrix, mostly negative cases."""

import pytest
from conftest import DANGER, REASON

from industrial_ops.auth import IDLE_SECONDS, PERMISSIONS, ROLES, SESSION_SECONDS, TOKEN_SECONDS

PASSWORD = "correct-horse-battery-staple"
ZERO = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def browser(plant):
    plant.auth.create_user("anna", "reviewer", PASSWORD)
    r = plant.client.post("/api/v1/session", json={"username": "anna", "password": PASSWORD})
    assert r.status_code == 200
    return r


ENDPOINTS = [
    ("incident:submit", "POST", "/incidents", {"summary": "Pump bearing vibration is rising", "asset": "PUMP-101"}),
    ("incident:read", "GET", "/incidents", None),
    ("incident:decide", "POST", f"/incidents/{ZERO}/decisions", {"action": "reject", "reason": REASON, "expected_version": 1}),
    ("incident:trace", "POST", f"/incidents/{ZERO}/trace", {"workflow": "w", "execution_id": "1", "step": "s", "outcome": "ok"}),
    ("audit:read", "GET", "/audit", None),
    ("audit:read", "GET", "/audit/verification", None),
    ("metrics:read", "GET", "/metrics", None),
    ("jobs:read", "GET", "/jobs", None),
    ("worker:tick", "POST", "/worker/tick", None),
    ("jobs:redrive", "POST", f"/jobs/{ZERO}/redrive", {"reason": REASON}),
    ("faults:set", "PUT", "/demo/fault", {"mode": "none"}),
]
USER_OF = {"operator": "operator", "reviewer": "reviewer", "safety_reviewer": "safety", "admin": "admin", "service": "n8n"}


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize(("permission", "method", "path", "body"), ENDPOINTS)
def test_every_endpoint_follows_the_matrix(plant, role, permission, method, path, body):
    r = plant.call(USER_OF[role], method, path, json=body, headers={"Idempotency-Key": "matrix-key-0001"})
    allowed = role in PERMISSIONS[permission]
    assert (r.status_code == 403) is not allowed, r.text


@pytest.mark.parametrize(("permission", "method", "path", "body"), ENDPOINTS)
def test_every_endpoint_needs_an_identity(plant, permission, method, path, body):
    assert plant.call(None, method, path, json=body).status_code == 401
    forged = {"Authorization": "Bearer iop_forged-token"}
    assert plant.call(None, method, path, json=body, headers=forged).status_code == 401


def test_identity_headers_and_parameters_from_the_client_are_ignored(plant):
    incident = plant.incident()
    r = plant.call(
        "operator",
        "POST",
        f"/incidents/{incident['id']}/decisions?role=admin",
        json={"action": "approve", "reason": REASON, "expected_version": 1},
        headers={"X-Role": "safety_reviewer", "X-User": "admin"},
    )
    assert r.status_code == 403 and plant.get(incident["id"])["status"] == "pending_review"


def test_tokens_expire_and_can_be_revoked(plant):
    plant.auth.revoke_tokens("operator")
    assert plant.call("operator", "GET", "/incidents").status_code == 401
    plant.clock.advance(TOKEN_SECONDS + 1)
    assert plant.call("reviewer", "GET", "/incidents").status_code == 401


def test_secrets_are_stored_only_as_hashes(plant, browser):
    raw = b"".join(p.read_bytes() for p in plant.settings.database.parent.glob("test.sqlite3*"))
    assert PASSWORD.encode() not in raw and plant.tokens["admin"].encode() not in raw
    assert browser.cookies["iop_session"].encode() not in raw


def test_session_cookie_is_protected(browser):
    cookie = browser.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_session_writes_need_csrf_token_and_own_origin(plant, browser):
    incident, csrf = plant.incident(), browser.json()["csrf"]
    url = f"/api/v1/incidents/{incident['id']}/decisions"
    body = {"action": "approve", "reason": REASON, "expected_version": 1}
    assert plant.client.get("/api/v1/incidents").status_code == 200
    assert plant.client.post(url, json=body).status_code == 403
    assert plant.client.post(url, json=body, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert plant.client.post(url, json=body, headers={"X-CSRF-Token": csrf, "Origin": "https://attacker.example"}).status_code == 403
    assert plant.client.post(url, json=body, headers={"X-CSRF-Token": csrf, "Origin": "http://testserver"}).status_code == 200


def test_login_from_another_website_is_refused(plant, browser):
    r = plant.client.post(
        "/api/v1/session", json={"username": "anna", "password": PASSWORD}, headers={"Origin": "https://attacker.example"}
    )
    assert r.status_code == 403


@pytest.mark.parametrize("seconds", [IDLE_SECONDS + 1, SESSION_SECONDS + 1])
def test_session_ends_when_idle_or_old(plant, browser, seconds):
    plant.clock.advance(seconds)
    assert plant.client.get("/api/v1/session").status_code == 401


def test_logout_ends_the_session_on_the_server(plant, browser):
    secret = browser.cookies["iop_session"]
    assert plant.client.delete("/api/v1/session", headers={"X-CSRF-Token": browser.json()["csrf"]}).status_code == 204
    assert plant.client.get("/api/v1/session", headers={"Cookie": f"iop_session={secret}"}).status_code == 401


def test_repeated_wrong_passwords_are_slowed_down(plant, browser):
    def attempt(password):
        return plant.client.post("/api/v1/session", json={"username": "anna", "password": password}).status_code

    assert [attempt("wrong") for _ in range(5)] == [401] * 5
    assert attempt(PASSWORD) == 429
    plant.clock.advance(301)
    assert attempt(PASSWORD) == 200


def test_unknown_user_and_wrong_password_look_the_same(plant, browser):
    a = plant.client.post("/api/v1/session", json={"username": "nobody", "password": "x"}).json()["error"]
    b = plant.client.post("/api/v1/session", json={"username": "anna", "password": "x"}).json()["error"]
    assert (a["code"], a["message"]) == (b["code"], b["message"])


def test_service_account_has_no_password_login(plant):
    assert plant.client.post("/api/v1/session", json={"username": "n8n", "password": "None"}).status_code == 401


def test_request_rate_is_limited(plant, make_plant, tmp_path):
    from dataclasses import replace

    from fastapi.testclient import TestClient

    from industrial_ops.api import create_app

    settings = replace(plant.settings, requests_per_minute=3)
    with TestClient(create_app(settings, pipeline=plant.client.app.state.pipeline, clock=plant.clock)) as client:
        headers = {"Authorization": f"Bearer {plant.tokens['operator']}"}
        codes = [client.get("/api/v1/incidents", headers=headers).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_weak_password_and_unknown_role_are_refused(plant):
    with pytest.raises(ValueError, match="16"):
        plant.auth.create_user("weak", "admin", "short")
    with pytest.raises(ValueError, match="role"):
        plant.auth.create_user("odd", "root")


def test_no_token_reaches_the_log(plant, caplog):
    caplog.set_level("INFO")
    plant.incident(DANGER)
    assert plant.tokens["operator"] not in caplog.text and "interlock" not in caplog.text
