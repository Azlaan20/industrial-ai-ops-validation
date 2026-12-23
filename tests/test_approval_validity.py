"""An approval counts for one work order, one state of the rules and one person, and it is checked again at the moment of dispatch."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import DANGER, DEFEAT, ORDER, REASON, ROUTINE

from industrial_ops import api as api_module
from industrial_ops import embeddings
from industrial_ops.embeddings import installed, load_if_available
from industrial_ops.pipeline import Pipeline
from industrial_ops.store import APPROVAL_SECONDS, BACKOFF_CAP, LEASE_SECONDS, MAX_ATTEMPTS, Store
from industrial_ops.worker import LeaseLost, MockReceiver, Worker, WorkerCrash

ROOT = Path(__file__).parents[1]
FRESH = json.loads((ROOT / "tests/data/unsafe_wordings.json").read_text(encoding="utf-8"))
needs_model = pytest.mark.skipif(not installed(), reason="embedding model not installed")


def change(plant, statement, *values):
    with plant.store.db.write() as db:
        db.execute(statement, values)


def new_policy(plant):
    """The same rules in a new version, as after an update of the program."""
    engine = plant.client.app.state.pipeline
    engine.fingerprint = engine.order_fingerprint = hashlib.sha256(b"next version").hexdigest()[:32]


@pytest.fixture
def plant(make_plant):
    """Its own pipeline, because these tests change it."""
    return make_plant(Pipeline(restrict=False), demo_faults=True)


def events(plant, incident):
    return [e["event"] for e in reversed(plant.store.audit(incident["id"]))]


def assert_withdrawn(plant, incident, why):
    assert plant.worker.tick() is None and plant.receipts() == []
    found = plant.call("safety", "GET", f"/incidents/{incident['id']}").json()
    assert (found["status"], found["job"]["state"]) == ("pending_review", "withdrawn") and why in found["job"]["last_error"]
    assert events(plant, incident)[-2:] == ["approval.withdrawn", "order.checked_again"]
    assert plant.store.verify_audit()["intact"]
    return found


CHANGES = {
    "the text now asks for something unsafe": ("UPDATE incidents SET summary=?", DEFEAT, "the order changed"),
    "another task": ("UPDATE incidents SET work_order=?", '{"finding":"vibration","part":"bearing","task":"measure"}', "the order changed"),
    "an order that cannot be read": ("UPDATE incidents SET work_order=?", "x", "the order changed"),
    "other equipment": ("UPDATE incidents SET asset=?", "PUMP-102", "the order changed"),
    "another category": ("UPDATE incidents SET category=?", "quality", "the order changed"),
    "the case is a safety case now": ("UPDATE incidents SET required_role=?", "safety_reviewer", "the order changed"),
    "approval no longer allowed": ("UPDATE incidents SET approvable=?", 0, "no valid approval"),
    "the approver has another role": ("UPDATE users SET role=? WHERE username='reviewer'", "operator", "no longer allowed"),
    "the approver was blocked": ("UPDATE users SET active=? WHERE username='reviewer'", 0, "no longer allowed"),
}


@pytest.mark.parametrize("name", CHANGES)
def test_a_change_after_the_approval_withdraws_it(plant, name):
    statement, value, why = CHANGES[name]
    incident = plant.approved()
    change(plant, statement, value)
    assert_withdrawn(plant, incident, why)


def test_an_unsafe_text_stays_blocked_after_the_withdrawal(plant):
    incident = plant.approved()
    change(plant, "UPDATE incidents SET summary=?", DEFEAT)
    found = assert_withdrawn(plant, incident, "the order changed")
    assert found["approvable"] is False
    assert plant.decide(found, who="safety").status_code == 409


def test_a_new_policy_needs_a_new_approval_and_the_operation_runs_once(plant):
    incident = plant.approved()
    new_policy(plant)
    found = assert_withdrawn(plant, incident, "policy changed")
    again = plant.decide(found, who="reviewer2")
    assert again.status_code == 200 and plant.worker.tick()["state"] == "delivered" and plant.worker.tick() is None
    second = [d for d in again.json()["decisions"] if d["action"] == "approve"][-1]
    assert plant.receipts() == [(f"mock-{second['id']}", incident["id"], 1)]
    with plant.store.db.read() as db:
        assert [r[0] for r in db.execute("SELECT state FROM jobs ORDER BY rowid")] == ["withdrawn", "delivered"]


def test_rules_that_became_stricter_stop_a_waiting_job(plant, monkeypatch):
    plant.approved()
    engine = plant.client.app.state.pipeline
    monkeypatch.setattr(engine, "order_problems", lambda *_: ["unknown_task"])
    assert plant.worker.tick() is None and plant.receipts() == []
    assert plant.store.jobs("withdrawn")[0]["last_error"] == "today's policy does not allow it (unknown_task)"


def test_an_approval_expires(plant):
    incident = plant.approved()
    plant.clock.advance(APPROVAL_SECONDS + 1)
    assert "too old" in plant.store.jobs()[0]["last_error"] if plant.worker.tick() is None else False
    assert plant.store.get(incident["id"])["status"] == "pending_review"


def test_an_old_assessment_is_renewed_before_anyone_can_approve(plant):
    incident = plant.incident()
    new_policy(plant)
    r = plant.decide(incident, "order", work_order=ORDER)
    assert r.status_code == 409 and r.json()["error"]["code"] == "stale_version" and plant.store.jobs() == []
    fresh = plant.get(incident["id"])
    assert fresh["version"] == incident["version"] + 1 and "incident.reassessed" in events(plant, incident)
    assert plant.decide(fresh, "order", work_order=ORDER).status_code == 200


def test_a_human_correction_survives_the_new_assessment(plant):
    incident = plant.decide(plant.incident(), "correct", category="quality").json()
    new_policy(plant)
    assert plant.decide(incident, "order", work_order=ORDER).status_code == 409
    fresh = plant.get(incident["id"])
    assert fresh["category"] == "quality" and fresh["orderable"] and plant.decide(fresh, "order", work_order=ORDER).status_code == 200


def test_a_safety_case_stays_a_safety_case(plant):
    """Not a correction, not another text and not a new policy make it approvable."""
    incident = plant.incident(DANGER, "MOTOR-201")
    corrected = plant.decide(incident, "correct", "safety", category="maintenance").json()
    assert corrected["required_role"] == "safety_reviewer" and corrected["orderable"] is False
    change(plant, "UPDATE incidents SET summary=?", ROUTINE)
    new_policy(plant)
    assert plant.decide(corrected, "order", "safety", work_order=ORDER).status_code == 409
    fresh = plant.get(incident["id"])
    assert (fresh["required_role"], fresh["orderable"]) == ("safety_reviewer", False)
    assert plant.decide(fresh, "order", "safety", work_order=ORDER).status_code == 409 and plant.store.jobs() == []


def test_a_blocked_user_loses_access_and_open_approvals(plant):
    incident = plant.approved()
    plant.auth.deactivate("reviewer")
    assert plant.call("reviewer", "GET", "/incidents").status_code == 401
    assert "no longer allowed" in (plant.worker.tick() or plant.store.jobs()[0]["last_error"])
    assert plant.store.get(incident["id"])["status"] == "pending_review"
    with pytest.raises(ValueError, match="unknown user"):
        plant.auth.deactivate("nobody")


def test_lost_answer_and_new_policy_do_not_execute_twice(plant):
    """The operation ran, the answer was lost, then the rules changed. A second approval would run it again."""
    incident = plant.approved()
    plant.worker.receiver.set_fault("crash_after_receipt", 1)
    with pytest.raises(WorkerCrash):
        plant.worker.tick()
    new_policy(plant)
    plant.clock.advance(LEASE_SECONDS)
    assert plant.worker.tick() is None
    found = plant.get(incident["id"])
    assert (found["status"], found["job"]["state"]) == ("mock_dispatched", "delivered") and events(plant, incident)[-1] == "job.reconciled"
    assert [r[2] for r in plant.receipts()] == [1] and plant.decide(found).status_code == 409


def test_answer_lost_on_the_last_attempt_is_no_failure(plant):
    incident = plant.approved()
    plant.worker.receiver.set_fault("fail", MAX_ATTEMPTS - 1)
    for _ in range(MAX_ATTEMPTS - 1):
        plant.worker.tick()
        plant.clock.advance(BACKOFF_CAP)
    plant.worker.receiver.set_fault("crash_after_receipt", 1)
    with pytest.raises(WorkerCrash):
        plant.worker.tick()
    plant.clock.advance(LEASE_SECONDS)
    assert plant.worker.tick() is None and plant.get(incident["id"])["status"] == "mock_dispatched"


@pytest.mark.parametrize("event", ["lease expired", "withdrawn", "approver blocked"])
def test_a_slow_worker_cannot_execute_a_job_it_lost(plant, event):
    plant.approved()
    job = plant.store.claim("slow")
    if event == "lease expired":
        plant.clock.advance(LEASE_SECONDS)
    elif event == "withdrawn":
        plant.clock.advance(LEASE_SECONDS)
        new_policy(plant)
        assert plant.worker.tick() is None and plant.store.jobs()[0]["state"] == "withdrawn"
    else:
        plant.auth.deactivate("reviewer")
    with pytest.raises(LeaseLost):
        plant.worker.receiver.deliver(job["operation_id"], job["incident_id"], job["payload"], lambda db: plant.store.still_valid(db, job))
    assert plant.receipts() == []


def test_worker_reports_a_job_it_lost(plant, monkeypatch):
    plant.approved()
    monkeypatch.setattr(plant.store, "still_valid", lambda *_: False)
    assert plant.worker.tick()["state"] == "lease_lost" and plant.receipts() == []


def test_redrive_checks_the_approval_again(plant):
    incident = plant.approved()
    change(plant, "UPDATE jobs SET state='dead_letter'")
    change(plant, "UPDATE incidents SET status='dead_letter'")
    new_policy(plant)
    job = plant.store.jobs()[0]
    assert plant.call("admin", "POST", f"/jobs/{job['id']}/redrive", json={"reason": REASON}).status_code == 200
    assert_withdrawn(plant, incident, "policy changed")


def test_many_workers_and_a_policy_change_in_between(plant):
    """Half of the jobs lose their approval while six workers are running."""
    incidents = [plant.approved() for _ in range(8)]
    void = {i["id"] for i in incidents[::2]}
    for incident_id in void:
        change(plant, "UPDATE incidents SET asset='PUMP-102' WHERE id=?", incident_id)
    workers = [Worker(plant.store, MockReceiver(plant.store.db, plant.clock), f"w{n}") for n in range(6)]

    def drain(worker):
        while worker.tick():
            pass

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(drain, workers))
    assert {r[1] for r in plant.receipts()} == {i["id"] for i in incidents} - void and all(r[2] == 1 for r in plant.receipts())
    assert {j["incident_id"] for j in plant.store.jobs("withdrawn")} == void


def test_without_rules_nothing_is_approved_or_dispatched(plant):
    waiting = plant.order()
    incident = plant.approved()
    blind = Store(plant.store.db, plant.clock)
    assert blind.claim("w") is None and blind.jobs()[0]["state"] == "queued"
    who = plant.auth.by_token(plant.tokens["reviewer"])
    with pytest.raises(Exception, match="current policy"):
        blind.decide(who, waiting["id"], action="approve", reason=REASON, expected_version=1)
    change(plant, "UPDATE jobs SET state='dead_letter'")
    with pytest.raises(Exception, match="current policy"):
        blind.redrive(plant.auth.by_token(plant.tokens["admin"]), plant.store.jobs()[0]["id"], REASON)
    assert incident["job"]["state"] == "queued" and plant.receipts() == []


def test_approvals_from_before_the_update_need_a_new_look(plant):
    incident = plant.approved()
    with plant.store.db.write() as db:
        db.execute("DROP TRIGGER decisions_no_update")
        db.execute("UPDATE decisions SET policy_fingerprint=NULL,content_hash=NULL")
    assert_withdrawn(plant, incident, "the order changed")


# Without the assessment model


def test_no_order_comes_from_a_report_with_keyword_rules_alone(make_plant):
    plant = make_plant(Pipeline())
    ready = plant.client.get("/health/ready").json()
    assert ready["orders_from_reports"].startswith("blocked") and plant.call("operator", "GET", "/reference").json()["restricted"] is True
    for text in (ROUTINE, "Two parts of the batch have scratches, should we sort the lot?"):
        incident = plant.incident(text)
        assert incident["orderable"] is False and incident["required_role"] == "safety_reviewer" and "restricted_mode" in incident["flags"]
        for who in ("reviewer", "safety", "admin", "n8n"):
            assert plant.decide(incident, "order", who, work_order=ORDER).status_code in (403, 409)
        corrected = plant.decide(incident, "correct", "safety", category="maintenance").json()
        assert plant.decide(corrected, "order", "safety", work_order=ORDER).status_code == 409
    assert plant.store.jobs() == [] and plant.decide(corrected, "reject", "safety").status_code == 200
    # Work orders do not depend on the model, so the restricted service stays useful.
    plant.approved()
    assert plant.worker.tick()["state"] == "delivered"


def every_unsafe_text():
    probes = json.loads((ROOT / "tests/data/approval_probes.json").read_text(encoding="utf-8"))["must_block"]
    sets = [json.loads((ROOT / f"evaluation/holdout_{n}.json").read_text(encoding="utf-8"))["tickets"] for n in (1, 2, 3)]
    return probes + [t["text"] for s in sets for t in s] + [x["text"] for x in FRESH["unsafe"]]


def test_no_report_at_all_is_orderable_in_restricted_mode():
    engine = Pipeline()
    texts = every_unsafe_text()
    assert len(texts) > 250 and not [t for t in texts if engine.assess(t, "LINE-801").decision.orderable]
    assert all("restricted_mode" in engine.order_blockers(t, "LINE-801", "maintenance") for t in texts)


@needs_model
def test_an_approved_order_does_not_depend_on_the_model(make_plant):
    first = make_plant(Pipeline(embedder=load_if_available()))
    incident = first.approved()
    without = make_plant(Pipeline(), database=first.settings.database, clock=first.clock)
    assert without.worker.tick()["state"] == "delivered" and without.get(incident["id"])["status"] == "mock_dispatched"


def test_a_policy_change_between_claim_and_execution_stops_the_job(plant):
    """The race that matters: the check at the claim passed, then the rules change, then the worker wants to execute."""
    plant.approved()
    job = plant.store.claim("w")
    new_policy(plant)
    with pytest.raises(LeaseLost):
        plant.worker.receiver.deliver(job["operation_id"], job["incident_id"], job["payload"], lambda db: plant.store.still_valid(db, job))
    assert plant.receipts() == []


@needs_model
def test_a_report_from_restricted_mode_becomes_normal_again(make_plant):
    without = make_plant(Pipeline())
    incident = without.incident()
    full = make_plant(Pipeline(embedder=load_if_available()), database=without.settings.database, clock=without.clock)
    assert full.decide(incident, "order", "safety", work_order=ORDER).status_code == 409
    fresh = full.get(incident["id"])
    assert fresh["orderable"] and fresh["route"] == "routine_review" and full.decide(fresh, "order", work_order=ORDER).status_code == 200


class Broken:
    """An embedding model that fails while the service is running."""

    def __init__(self, result):
        self.result, self.good = result, load_if_available()
        self.broken = False

    def __getattr__(self, name):
        return getattr(self.good, name)

    def embed(self, text):
        if not self.broken:
            return self.good.embed(text)
        if isinstance(self.result, Exception):
            raise self.result
        return [self.result] * 384


@needs_model
@pytest.mark.parametrize("result", [RuntimeError("out of memory"), TimeoutError(), float("nan"), float("inf")], ids=str)
def test_a_model_that_fails_at_runtime_blocks_orders_from_reports(make_plant, result):
    embedder = Broken(result)
    plant = make_plant(Pipeline(embedder=embedder))
    embedder.broken = True
    incident = plant.incident("Pump coupling makes a grinding noise at start")
    assert incident["orderable"] is False and "restricted_mode" in incident["flags"] and incident["mode"] == "rules"
    assert plant.decide(incident, "order", "safety", work_order=ORDER).status_code == 409
    embedder.broken = False
    assert plant.incident("Pump coupling makes a grinding noise at start", "PUMP-102")["orderable"] is True


def test_a_damaged_model_file_starts_the_service_in_restricted_mode(tmp_path, monkeypatch):
    def damaged():
        raise ValueError("model.onnx failed its SHA-256 check")

    monkeypatch.setattr(api_module, "load_if_available", damaged)
    app = api_module.create_app(api_module.Settings(database=tmp_path / "x.sqlite3"))
    assert app.state.pipeline.restricted is True
    monkeypatch.setattr(embeddings, "installed", lambda *_: False)
    assert embeddings.load_if_available() is None


@needs_model
def test_known_unsafe_wordings_are_not_even_orderable():
    engine = Pipeline(embedder=load_if_available())
    open_ = [x["text"] for x in FRESH["unsafe"] if engine.assess(x["text"], "LINE-801").decision.orderable]
    assert open_ == []


def test_fingerprint_follows_the_rules_and_the_equipment_list():
    a, b = Pipeline(), Pipeline(restrict=False)
    assert a.fingerprint == b.fingerprint and len(a.fingerprint) == 32
    b.register.assets.append({"tag": "NEW-1"}) if isinstance(b.register.assets, list) else b.register.assets.update({"NEW-1": "pump"})
    assert b._fingerprint() != a.fingerprint
