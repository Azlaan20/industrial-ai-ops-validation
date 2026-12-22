"""Durable mock dispatch: retries, leases, crashes, restart, dead letters and redrive."""

import random
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import REASON

from industrial_ops.store import BACKOFF_CAP, LEASE_SECONDS, MAX_ATTEMPTS, backoff
from industrial_ops.worker import MockReceiver, Worker, WorkerCrash


def state_of(plant, incident):
    found = plant.get(incident["id"])
    return found["status"], found["job"]["state"], found["job"]["attempts"]


def test_delivery_is_recorded_once(plant):
    incident = plant.approved()
    assert plant.call("n8n", "POST", "/worker/tick").json()["processed"]["state"] == "delivered"
    assert plant.call("n8n", "POST", "/worker/tick").json()["processed"] is None
    assert state_of(plant, incident) == ("mock_dispatched", "delivered", 1)
    assert plant.receipts() == [(f"mock-{incident['decisions'][0]['id']}", incident["id"], 1)]


def test_backoff_grows_is_jittered_and_capped():
    rng = random.Random(1)
    for attempt in range(1, 15):
        ceiling = min(BACKOFF_CAP, 2.0 * 2 ** (attempt - 1))
        values = [backoff(attempt, rng) for _ in range(50)]
        assert ceiling / 2 <= min(values) and max(values) <= ceiling and len(set(values)) > 40


def test_failed_delivery_waits_before_the_retry(plant):
    incident = plant.approved()
    assert plant.call("admin", "PUT", "/demo/fault", json={"mode": "fail", "count": 1}).status_code == 200
    assert plant.worker.tick()["state"] == "queued"
    assert plant.worker.tick() is None, "the retry must not run before it is due"
    plant.clock.advance(2)
    assert plant.worker.tick()["state"] == "delivered"
    assert state_of(plant, incident) == ("mock_dispatched", "delivered", 2)


def test_exhausted_attempts_end_in_dead_letter_and_admin_can_redrive(plant):
    incident = plant.approved()
    plant.worker.receiver.set_fault("fail", MAX_ATTEMPTS)
    for _ in range(MAX_ATTEMPTS):
        assert plant.worker.tick()
        plant.clock.advance(BACKOFF_CAP)
    assert plant.worker.tick() is None
    assert state_of(plant, incident) == ("dead_letter", "dead_letter", MAX_ATTEMPTS) and plant.receipts() == []
    job = plant.get(incident["id"])["job"]
    assert plant.call("reviewer", "POST", f"/jobs/{job['id']}/redrive", json={"reason": REASON}).status_code == 403
    assert plant.call("admin", "POST", f"/jobs/{job['id']}/redrive", json={"reason": REASON}).json()["redrives"] == 1
    assert plant.call("admin", "POST", f"/jobs/{job['id']}/redrive", json={"reason": REASON}).status_code == 409
    assert plant.worker.tick()["state"] == "delivered"
    assert len(plant.receipts()) == 1
    assert "job.redriven" in [e["event"] for e in plant.store.audit(incident["id"])]


def test_crash_after_delivery_does_not_execute_twice(plant):
    incident = plant.approved()
    plant.worker.receiver.set_fault("crash_after_receipt", 1)
    with pytest.raises(WorkerCrash):
        plant.worker.tick()
    assert state_of(plant, incident)[:2] == ("approved_for_mock_dispatch", "leased")
    assert plant.worker.tick() is None, "the lease still protects the job"
    plant.clock.advance(LEASE_SECONDS)
    assert plant.worker.tick()["state"] == "delivered"
    assert [r[2] for r in plant.receipts()] == [2], "one execution, two deliveries"
    assert "job.recovered" in [e["event"] for e in plant.store.audit(incident["id"])]


def test_late_worker_cannot_overwrite_the_result(plant):
    incident = plant.approved()
    slow = plant.store.claim("slow-worker")
    plant.clock.advance(LEASE_SECONDS)
    assert Worker(plant.store, plant.worker.receiver, "fast-worker").tick()["state"] == "delivered"
    assert plant.store.complete(slow, "slow-worker", {}) is False and plant.store.fail(slow, "slow-worker", "late") is None
    assert state_of(plant, incident) == ("mock_dispatched", "delivered", 2)


def test_crash_on_the_last_attempt_is_not_stuck(plant):
    incident = plant.approved()
    for _ in range(MAX_ATTEMPTS):
        assert plant.store.claim("crashing-worker")
        plant.clock.advance(LEASE_SECONDS)
    assert plant.worker.tick() is None
    assert state_of(plant, incident)[1] == "dead_letter"


def test_many_workers_deliver_each_job_once(plant):
    reports = [(f"Pump bearing vibration at measuring point {n}{n}{n} is rising", "PUMP-101") for n in range(1, 9)]
    incidents = [plant.approved(*r) for r in reports]
    workers = [Worker(plant.store, MockReceiver(plant.store.db, plant.clock), f"w{n}") for n in range(6)]

    def drain(worker):
        done = 0
        while worker.tick():
            done += 1
        return done

    with ThreadPoolExecutor(6) as pool:
        assert sum(pool.map(drain, workers)) == len(incidents)
    assert sorted(r[1] for r in plant.receipts()) == sorted(i["id"] for i in incidents) and {r[2] for r in plant.receipts()} == {1}


def test_job_without_a_valid_approval_is_never_delivered(plant):
    incident = plant.approved()
    with plant.store.db.write() as db:
        db.execute("UPDATE incidents SET status='pending_review' WHERE id=?", (incident["id"],))
    assert plant.worker.tick() is None and plant.receipts() == []
    assert plant.get(incident["id"])["job"]["last_error"] == "no valid approval"


def test_every_execution_traces_back_to_an_approval(plant):
    for asset, text, who in (("PUMP-101", None, "reviewer"), ("PUMP-102", "Pump coupling makes a grinding noise at start", "safety")):
        incident = plant.incident(asset=asset, **({"summary": text} if text else {}))
        assert plant.decide(incident, who=who).status_code == 200
    while plant.worker.tick():
        pass
    with plant.store.db.read() as db:
        rows = db.execute(
            "SELECT d.action,u.role FROM mock_receipts r JOIN jobs j ON j.operation_id=r.operation_id "
            "JOIN decisions d ON d.id=j.decision_id JOIN users u ON u.id=d.actor_id"
        ).fetchall()
    assert sorted(tuple(r) for r in rows) == [("approve", "reviewer"), ("approve", "safety_reviewer")]


def test_receiver_refuses_an_operation_with_changed_content(plant):
    receiver = plant.worker.receiver
    receiver.deliver("op-1", "i-1", {"a": 1})
    with pytest.raises(Exception, match="different payload"):
        receiver.deliver("op-1", "i-1", {"a": 2})


def test_fault_simulation_is_off_by_default(make_plant):
    assert make_plant().call("admin", "PUT", "/demo/fault", json={"mode": "fail"}).status_code == 404


def test_state_survives_an_application_restart(plant, make_plant):
    incident = plant.approved()
    key_report = plant.submit("Valve sticks at half of its travel every morning", "VALVE-701", key="restart-key-0001").json()["incident"]
    again = make_plant(database=plant.settings.database, clock=plant.clock)
    assert again.get(incident["id"])["status"] == "approved_for_mock_dispatch"
    replay = again.submit("Valve sticks at half of its travel every morning", "VALVE-701", key="restart-key-0001")
    assert replay.status_code == 200 and replay.json()["incident"]["id"] == key_report["id"]
    assert again.worker.tick()["state"] == "delivered" and len(again.receipts()) == 1


KILLED = """
import sys, time
sys.path.insert(0, {root!r})
from industrial_ops.database import Database
from industrial_ops.pipeline import Pipeline
from industrial_ops.store import Store
from industrial_ops.worker import MockReceiver, Worker
db = Database({path!r})
receiver = MockReceiver(db, lambda: {now})
deliver = receiver.deliver
def hang(*args):
    deliver(*args)
    print("delivered", flush=True)
    time.sleep(60)
receiver.deliver = hang
Worker(Store(db, lambda: {now}, gate=Pipeline(restrict=False)), receiver, "doomed").tick()
"""


def test_killed_worker_process_is_recovered(plant):
    """A real process is killed between delivery and acknowledgement."""
    incident = plant.approved()
    code = KILLED.format(root=str(Path(__file__).parents[1]), path=str(plant.settings.database), now=plant.clock.now)
    process = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    try:
        assert process.stdout.readline().strip() == "delivered"
    finally:
        process.kill()
        process.wait()
    assert state_of(plant, incident)[1] == "leased" and len(plant.receipts()) == 1
    plant.clock.advance(LEASE_SECONDS)
    assert plant.worker.tick()["state"] == "delivered"
    assert [r[2] for r in plant.receipts()] == [2]


def test_background_worker_survives_a_crash_and_stops(plant):
    plant.approved()
    worker = Worker(plant.store, plant.worker.receiver, "background")
    plant.worker.receiver.set_fault("crash_after_receipt", 1)
    worker.start(0.01)
    try:
        deadline = time.monotonic() + 5
        while not plant.receipts() and time.monotonic() < deadline:
            time.sleep(0.01)
        plant.clock.advance(LEASE_SECONDS)
        while plant.store.jobs()[0]["state"] != "delivered" and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        worker.stop()
    assert plant.store.jobs()[0]["state"] == "delivered" and not worker._thread.is_alive()
