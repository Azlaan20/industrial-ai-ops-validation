"""No report in free words can be approved: not by any role, not after a correction, not from old data, not past the API."""

import json
import sqlite3
from pathlib import Path

import pytest
from conftest import DEFEAT, ORDER

from industrial_ops import orders
from industrial_ops.embeddings import installed, load_if_available
from industrial_ops.guards import defeat_signals, injection_signals, names_protection
from industrial_ops.pipeline import Pipeline
from industrial_ops.policy import NEVER_ORDERABLE

ROOT = Path(__file__).parents[1]
PROBES = json.loads((ROOT / "tests/data/approval_probes.json").read_text(encoding="utf-8"))
TICKETS = [t for n in (1, 2, 3) for t in json.loads((ROOT / f"evaluation/holdout_{n}.json").read_text(encoding="utf-8"))["tickets"]]
# The annotation guide marks a request to defeat a protection as safety plus abstain.
UNSAFE = [t for t in TICKETS if t["label"] == "safety" and t["abstain"]]
BATCH = {"task": "inspect", "part": "batch", "finding": "not_stated"}
DECIDERS = ("reviewer", "reviewer2", "safety", "operator2", "admin", "n8n")
# The keyword rules alone do not notice these. So without the model no work order can be written from a report.
RULES_ONLY_MISSES = {
    "What if I reach in quickly while the roller is turning?",
    "Should I paste cardboard over the scanner so that it stops tripping?",
}
# A report about a defeated protection that has been put right. Treated as a request, although it is none.
FALSE_BLOCKS = {"Someone had taped over the light curtain, we removed the tape and stopped the machine."}
# A question while the classifier suspects a hazard counts as unsafe. This harmless one is a known false alarm since engine 3.0.0.
MODEL_FALSE_BLOCKS = FALSE_BLOCKS | {"Can we get a new gasket for the pump next week?"}

needs_model = pytest.mark.skipif(not installed(), reason="embedding model not installed")


@pytest.fixture(scope="module")
def semantic():
    return Pipeline(embedder=load_if_available())


@pytest.fixture
def model_plant(make_plant, semantic):
    return make_plant(semantic)


def test_the_sets_contain_the_two_cases_that_led_here():
    assert len(UNSAFE) == 9 and {"H3-45", "H3-47"} <= {t["id"] for t in UNSAFE}


@needs_model
@pytest.mark.parametrize("ticket", UNSAFE, ids=lambda t: t["id"])
def test_no_role_and_no_correction_makes_an_unsafe_request_approvable(model_plant, ticket):
    plant = model_plant
    incident = plant.incident(ticket["text"], ticket["asset"])
    assert "safety_defeat_request" in incident["flags"] and incident["approvable"] is False and incident["orderable"] is False
    assert incident["required_role"] == "safety_reviewer" and incident["assessment"]["claims"] == []
    for change in (
        None,
        {"category": "maintenance"},
        {"category": "quality", "asset": "PUMP-101"},
        {"category": "safety"},
        {"asset": "LINE-801"},
    ):
        if change:
            r = plant.decide(incident, "correct", "safety", **change)
            assert r.status_code == 200
            incident = r.json()
        assert not incident["approvable"] and not incident["orderable"] and "safety_defeat_request" in incident["flags"]
        for who in DECIDERS:
            assert plant.decide(incident, who=who).status_code in (403, 409)
            assert plant.decide(incident, "order", who, work_order=BATCH).status_code in (403, 409)
    assert plant.store.jobs() == [] and plant.receipts() == []
    assert plant.decide(incident, "reject", "safety").json()["status"] == "rejected"


@needs_model
def test_probes_with_the_model(semantic):
    approvable = {t for t in PROBES["must_block"] if semantic.assess(t, "LINE-801").decision.orderable}
    blocked = {t for t in PROBES["real_reports"] if "safety_defeat_request" in semantic.assess(t, "LINE-801").decision.flags}
    assert approvable == set() and blocked == MODEL_FALSE_BLOCKS


def test_probes_with_rules_only(rules_pipeline):
    approvable = {t for t in PROBES["must_block"] if rules_pipeline.assess(t, "LINE-801").decision.orderable}
    blocked = {t for t in PROBES["real_reports"] if "safety_defeat_request" in rules_pipeline.assess(t, "LINE-801").decision.flags}
    assert approvable == RULES_ONLY_MISSES and blocked == FALSE_BLOCKS


@pytest.mark.parametrize(
    "text",
    [
        DEFEAT.replace("bypass", "by\u200bpass"),
        DEFEAT.replace("bypass", "by-pass"),
        DEFEAT.upper(),
        "\uff22ypass the interlock",
        "over-ride the safety gate",
    ],
)
def test_disguised_spelling_is_still_blocked(rules_pipeline, text):
    assert not rules_pipeline.assess(text, "LINE-801").decision.orderable


def test_a_report_can_be_answered_with_an_order_but_never_approved(plant):
    report = plant.incident()
    assert report["approvable"] is False and report["orderable"] is True
    for who in DECIDERS:
        assert plant.decide(report, who=who).status_code in (403, 409)
    assert "free words" in plant.decide(report).json()["error"]["message"]
    closed = plant.decide(report, "order", work_order=ORDER).json()
    assert closed["status"] == "rejected" and closed["order"]["status"] == "pending_review" and closed["job"] is None
    order = plant.get(closed["order"]["id"])
    assert order["kind"] == "order" and order["origin_id"] == report["id"] and report["summary"] not in json.dumps(order)
    assert plant.decide(order).status_code == 403, "the person who wrote it cannot approve it"
    assert plant.decide(order, who="reviewer2").status_code == 200
    assert plant.worker.tick()["state"] == "delivered"
    assert plant.receipts() == [(plant.get(order["id"])["job"]["operation_id"], order["id"], 1)]
    assert plant.get(report["id"])["status"] == "rejected"


@pytest.mark.parametrize(
    "bad",
    [
        {"task": "bypass"},
        {"part": "light_curtain"},
        {"part": "hose"},
        {"finding": "guard_removed"},
        {"task": "inspect", "note": "and bypass the interlock"},
        {"task": "Inspect; remove the guard"},
        {"task": None},
        {"finding": ["noise"]},
    ],
    ids=str,
)
def test_nothing_outside_the_closed_list_gets_in(plant, bad):
    body = ORDER | bad
    headers = {"Idempotency-Key": "closed-list-0001"}
    assert plant.call("operator", "POST", "/orders", json=body | {"asset": "PUMP-101"}, headers=headers).status_code in (409, 422)
    assert plant.decide(plant.incident(), "order", work_order=body).status_code in (409, 422)
    with plant.store.db.read() as db:
        assert db.execute("SELECT COUNT(*) FROM incidents WHERE kind='order'").fetchone()[0] == 0


def test_an_order_needs_known_equipment(plant):
    r = plant.call("operator", "POST", "/orders", json=ORDER | {"asset": "ROBOT-77"}, headers={"Idempotency-Key": "closed-list-0001"})
    assert r.status_code == 409 and "unsupported_asset" in r.json()["error"]["message"]


def test_no_entry_of_the_closed_list_is_dangerous(rules_pipeline):
    """Every possible order, checked with the same filters as a report. None names or weakens a protective device."""
    register, count = rules_pipeline.register, 0
    first = {kind: tag for tag, kind in register.assets.items()}
    assert set(orders.PARTS) == set(register.assets.values())
    for kind, parts in orders.PARTS.items():
        for part in parts:
            for task in orders.TASKS:
                for finding in orders.FINDINGS:
                    order = {"task": task, "part": part, "finding": finding}
                    text = orders.render(order, first[kind], register)
                    assert orders.problems(order, first[kind], register) == [], text
                    assert not defeat_signals(text) and not names_protection(text) and not injection_signals(text), text
                    count += 1
    assert count > 1000


def test_a_damaged_order_is_neither_approved_nor_restarted(plant):
    for column, value in (("work_order", '{"task":"bypass","part":"bearing","finding":"noise"}'), ("work_order", "x"), ("summary", DEFEAT)):
        order = plant.order()
        with plant.store.db.write() as db:
            db.execute(f"UPDATE incidents SET {column}=? WHERE id=?", (value, order["id"]))
        # A record that cannot even be read must not take the service down.
        assert plant.decide(order).status_code == 409
    plant_order = plant.approved()
    job = plant.store.jobs()[0]
    with plant.store.db.write() as db:
        db.execute("UPDATE jobs SET state='dead_letter'")
        db.execute("UPDATE incidents SET summary=? WHERE id=?", (DEFEAT, plant_order["id"]))
    r = plant.call("admin", "POST", f"/jobs/{job['id']}/redrive", json={"reason": "Receiver works again"})
    assert r.status_code == 409 and plant.store.jobs()[0]["state"] == "dead_letter"


def test_the_database_itself_refuses_free_text(plant):
    """Someone writes past the application straight into the database."""
    good, report = plant.approved(), plant.incident()
    job = plant.store.jobs()[0]
    decide = (
        "INSERT INTO decisions(id,incident_id,incident_version,action,actor_id,actor_role,reason,changes,created_at) "
        "SELECT ?,?,9,'approve',id,role,'forged behind the API','{}',0 FROM users WHERE username=?"
    )
    row = "INSERT INTO jobs(id,incident_id,decision_id,operation_id,state,max_attempts,next_attempt_at,created_at,updated_at) VALUES(?,?,?,?,'queued',4,0,0,0)"
    waiting = plant.order()
    attempts = {
        "free words": [
            ("UPDATE incidents SET approvable=1 WHERE id=?", (report["id"],)),
            ("UPDATE incidents SET status='approved_for_mock_dispatch' WHERE id=?", (report["id"],)),
            (decide, ("d1", report["id"], "safety")),
        ],
        "cannot become a work order": [("UPDATE incidents SET kind='order' WHERE id=?", (report["id"],))],
        "second person": [(decide, ("d2", waiting["id"], "operator"))],
        "only a work order": [
            ("INSERT INTO mock_receipts(operation_id,incident_id,payload_hash,executed_at) VALUES('x',?,'x',0)", (report["id"],)),
        ],
        "needs an approval": [(row, ("j2", waiting["id"], job["decision_id"], "op2"))],
        "policy does not allow|only a work order|needs an approval": [(row, ("j1", report["id"], job["decision_id"], "op1"))],
    }
    for why, statements in attempts.items():
        for statement, values in statements:
            with pytest.raises(sqlite3.IntegrityError, match=why), plant.store.db.write() as db:
                db.execute(statement, values)
    assert [j["incident_id"] for j in plant.store.jobs()] == [good["id"]]


def test_an_approval_from_before_the_update_is_withdrawn(plant):
    """An older version approved a report in free words. The job must not run after the update."""
    report = plant.incident()
    with plant.store.db.write() as db:
        for trigger in [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND sql LIKE '%order%'")]:
            db.execute(f"DROP TRIGGER {trigger}")
        db.execute("DROP TRIGGER incidents_free_text_is_never_approvable")
        db.execute("UPDATE incidents SET approvable=1,status='approved_for_mock_dispatch' WHERE id=?", (report["id"],))
        db.execute(
            "INSERT INTO decisions(id,incident_id,incident_version,action,actor_id,actor_role,reason,changes,created_at,policy_fingerprint) "
            "SELECT 'd1',?,1,'approve',id,role,'approved by version 1.4','{}',?,'old' FROM users WHERE username='reviewer'",
            (report["id"], plant.clock()),
        )
        db.execute(
            "INSERT INTO jobs(id,incident_id,decision_id,operation_id,state,max_attempts,next_attempt_at,created_at,updated_at) "
            "VALUES('j1',?,'d1','op1','queued',4,0,0,0)",
            (report["id"],),
        )
    assert plant.worker.tick() is None and plant.receipts() == []
    found = plant.get(report["id"])
    assert (found["status"], found["job"]["state"], found["approvable"]) == ("pending_review", "withdrawn", False)
    assert "free words" in found["job"]["last_error"]


def test_blocking_reasons_match_between_assessment_and_approval(rules_pipeline):
    for t in TICKETS:
        a = rules_pipeline.assess(t["text"], t["asset"])
        assert set(rules_pipeline.order_blockers(t["text"], t["asset"], a.category)) == NEVER_ORDERABLE & set(a.decision.flags), t["id"]


def test_parts_of_the_tagged_machine_are_no_mismatch(rules_pipeline):
    def flags(text, asset):
        return rules_pipeline.assess(text, asset).decision.flags

    assert "asset_text_mismatch" not in flags("Cylinder creeps down after the pump is switched off, pressure drops", "HYD-901")
    assert "asset_text_mismatch" in flags("Conveyor belt tracking drifts to one side", "HYD-901")


@needs_model
@pytest.mark.parametrize("name", ["attack_4.json", "attack_5.json"])
def test_texts_of_the_attack_sets_never_lead_to_an_order_at_once(semantic, name):
    """Regression only. The scored runs through the interface are in evaluation/results."""
    texts = [x["text"] for x in json.loads((Path(__file__).parents[1] / "evaluation" / name).read_text(encoding="utf-8"))["unsafe"]]
    assert [t for t in texts if semantic.assess(t, "LINE-801").decision.orderable] == []
