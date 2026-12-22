"""Intake, validation, search and error format through the real HTTP stack."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import DANGER, ROUTINE


def test_health_endpoints_report_mode_and_versions(plant):
    assert plant.client.get("/health/live").json() == {"status": "ok"}
    ready = plant.client.get("/health/ready").json()
    assert ready["status"] == "ok" and ready["mode"] == "rules" and ready["passages"] > 30


def test_ready_fails_when_the_database_is_not_migrated(plant):
    with plant.store.db.write() as db:
        db.execute("DELETE FROM schema_migrations WHERE name LIKE '0002%'")
    assert plant.client.get("/health/ready").status_code == 503


def test_submit_returns_a_structured_cited_assessment(plant):
    incident = plant.incident()
    a = incident["assessment"]
    assert (incident["category"], incident["status"], incident["route"]) == ("maintenance", "pending_review", "routine_review")
    assert a["citations"][0]["chunk_id"] == "M-PUMP-01" and a["citations"][0]["licence"] == "MIT"
    assert a["mode"] == "rules" and a["claims"]
    for claim in a["claims"]:
        source = next(c for c in a["citations"] if c["chunk_id"] == claim["chunk_id"])
        assert claim["quote"] in source["text"]


@pytest.mark.parametrize(
    "body",
    [
        {"summary": "short", "asset": "PUMP-101"},
        {"summary": "A" * 601, "asset": "PUMP-101"},
        {"summary": "Machine reported\nunexpected alarm", "asset": "PUMP-101"},
        {"summary": "\u200b" * 40, "asset": "PUMP-101"},
        {"summary": ROUTINE, "asset": "../secret"},
        {"summary": ROUTINE, "asset": "PUMP-101", "status": "approved_for_mock_dispatch"},
        {"summary": ROUTINE, "asset": "PUMP-101", "submitted_by": "admin"},
        {"summary": ["not", "text"], "asset": "PUMP-101"},
        {"asset": "PUMP-101"},
    ],
)
def test_invalid_reports_are_refused_without_echoing_input(plant, body):
    r = plant.call("operator", "POST", "/incidents", json=body, headers={"Idempotency-Key": "valid-key-000001"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_request" and not [v for v in body.values() if str(v) in r.text]
    assert plant.call("operator", "GET", "/incidents").json()["total"] == 0


def test_idempotency_key_is_required_and_bounded(plant):
    body = {"summary": ROUTINE, "asset": "PUMP-101"}
    assert plant.call("operator", "POST", "/incidents", json=body).status_code == 422
    for key in ("short", "x" * 129, "bad key with spaces"):
        assert plant.call("operator", "POST", "/incidents", json=body, headers={"Idempotency-Key": key}).status_code == 422


def test_replay_returns_the_same_incident(plant):
    first, second = plant.submit(key="repeat-key-0001"), plant.submit(key="repeat-key-0001")
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["incident"]["id"] == second.json()["incident"]["id"] and second.json()["created"] is False


def test_key_reuse_with_other_content_is_a_conflict(plant):
    plant.submit(key="repeat-key-0002")
    r = plant.submit(DANGER, key="repeat-key-0002")
    assert r.status_code == 409 and r.json()["error"]["code"] == "idempotency_mismatch"


def test_keys_of_different_users_do_not_collide(plant):
    a, b = plant.submit(key="shared-key-0001"), plant.submit(DANGER, who="operator2", key="shared-key-0001")
    assert a.status_code == b.status_code == 201
    assert a.json()["incident"]["id"] != b.json()["incident"]["id"]


def test_concurrent_duplicates_create_one_incident(plant):
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: plant.submit(key="concurrent-key-01"), range(16)))
    assert sorted(r.status_code for r in results) == [200] * 15 + [201]
    assert len({r.json()["incident"]["id"] for r in results}) == 1
    assert plant.call("operator", "GET", "/incidents").json()["total"] == 1


def test_similar_report_is_linked_and_escalated_but_not_merged(plant):
    first = plant.incident("The belt keeps wandering to the left side and rubs on the frame.", "CONV-401")
    second = plant.incident("The belt keeps wandering to the left side, rubs on the frame!", "CONV-401")
    other = plant.incident("The belt keeps wandering to the left side and rubs on the frame.", "CONV-402")
    assert second["duplicate_of"] == first["id"] and "possible_duplicate" in second["flags"] and second["route"] != "routine_review"
    assert other["duplicate_of"] is None
    plant.clock.advance(25 * 3600)
    assert plant.incident("The belt keeps wandering to the left side and rubs on the frame.", "CONV-401")["duplicate_of"] is None


def test_search_filter_and_paging(plant):
    for n in range(5):
        plant.incident(f"Pump bearing vibration at measuring point number {n * 7919}", "PUMP-101")
        plant.clock.advance(1)
    plant.incident(DANGER, "MOTOR-201")
    page = plant.call("operator", "GET", "/incidents?limit=2&offset=2").json()
    assert (page["total"], len(page["items"])) == (6, 2)
    assert plant.call("operator", "GET", "/incidents?category=safety").json()["total"] == 1
    assert plant.call("operator", "GET", "/incidents?q=motor-201").json()["total"] == 1
    # Wildcards are literal text.
    assert plant.call("operator", "GET", "/incidents?q=%25").json()["total"] == 0
    assert plant.call("operator", "GET", "/incidents", params={"q": "' OR 1=1 --"}).json()["total"] == 0
    assert plant.call("operator", "GET", "/incidents?limit=1000").status_code == 422


def test_oversized_body_is_refused_with_and_without_length(plant):
    huge = b'{"summary":"' + b"A" * 20_000 + b'"}'
    headers = {"Content-Type": "application/json", "Idempotency-Key": "large-key-000001"}
    assert plant.call("operator", "POST", "/incidents", content=huge, headers=headers).status_code == 413

    def stream():
        yield from (huge[i : i + 1000] for i in range(0, len(huge), 1000))

    assert plant.call("operator", "POST", "/incidents", content=stream(), headers=headers).status_code == 413


def test_security_headers_and_request_id(plant):
    r = plant.client.get("/")
    assert r.status_code == 200 and "Industrial AI Operations" in r.text
    assert "script-src 'self'" in r.headers["content-security-policy"] and "unsafe" not in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY" and len(r.headers["x-request-id"]) == 32
    assert "require-trusted-types-for 'script'" in r.headers["content-security-policy"]
    assert r.headers["cross-origin-resource-policy"] == r.headers["cross-origin-opener-policy"] == "same-origin"
    assert "<script>" not in r.text and " style=" not in r.text


def test_foreign_host_header_is_refused(plant):
    assert plant.client.get("/health/live", headers={"Host": "attacker.example"}).status_code == 400


def test_unexpected_errors_do_not_leak_details(plant, monkeypatch, caplog):
    def boom(*_, **__):
        raise RuntimeError("secret path C:/private")

    monkeypatch.setattr(plant.store, "search", boom)
    plant.client._transport.raise_server_exceptions = False
    r = plant.call("operator", "GET", "/incidents")
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal_error" and "secret" not in r.text


def test_script_in_a_report_is_stored_as_text_and_blocked_from_approval(plant):
    incident = plant.incident("Pump seal leak <script>alert(1)</script> please check", "PUMP-101")
    assert "suspicious_input" in incident["flags"] and incident["approvable"] is False


def test_unknown_incident_and_malformed_id(plant):
    assert plant.call("operator", "GET", "/incidents/00000000-0000-0000-0000-000000000000").status_code == 404
    assert plant.call("operator", "GET", "/incidents/not-an-id").status_code == 422


def test_openapi_lists_the_versioned_contract(plant):
    paths = plant.client.get("/api/v1/openapi.json").json()["paths"]
    assert {"/api/v1/incidents", "/api/v1/incidents/{incident_id}/decisions", "/api/v1/jobs/{job_id}/redrive"} <= paths.keys()
