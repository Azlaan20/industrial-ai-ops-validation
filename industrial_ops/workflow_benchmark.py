"""Run whole incidents through the HTTP API: report, assessment, decision, mock dispatch, faults.

The reviewer is simulated: it approves what policy offers for routine review and rejects the rest. The
numbers describe the workflow, not the judgement of a real person. Time is simulated for retries and leases.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from .api import create_app
from .benchmark import percentile, wilson
from .config import Settings
from .orders import PARTS
from .pipeline import Pipeline
from .store import BACKOFF_CAP, LEASE_SECONDS, MAX_ATTEMPTS

REASON = "Simulated decision of the workflow benchmark"
ROLES = {"operator": "operator", "reviewer": "reviewer", "safety": "safety_reviewer", "admin": "admin", "n8n": "service"}


def peak_memory_mb() -> float | None:
    """Peak resident memory of this process."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD), ("peak", ctypes.c_size_t), ("rest", ctypes.c_size_t * 7)]

        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        ctypes.windll.kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        read = ctypes.windll.kernel32.K32GetProcessMemoryInfo
        read.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        return round(counters.peak / 2**20, 1) if read(ctypes.windll.kernel32.GetCurrentProcess(), counters, counters.cb) else None
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / (2**20 if sys.platform == "darwin" else 2**10), 1)


class Run:
    def __init__(self, database: Path, rules_only: bool):
        self.now = 1_800_000_000.0
        self.app = create_app(
            Settings(database=database, rules_only=rules_only, worker_interval=0, demo_faults=True, requests_per_minute=10**6),
            # Rules only: scored as a baseline. The service itself would not allow any approval in this mode.
            pipeline=Pipeline(restrict=False) if rules_only else None,
            clock=lambda: self.now,
        )
        self.client = TestClient(self.app)
        for name, role in ROLES.items():
            self.app.state.auth.create_user(name, role)
        self.tokens = {name: self.app.state.auth.create_token(name, "benchmark") for name in ROLES}
        self.submit_ms: list[float] = []
        self.decide_ms: list[float] = []

    def call(self, who: str, method: str, path: str, **kwargs: Any) -> Any:
        headers = {"Authorization": f"Bearer {self.tokens[who]}", **kwargs.pop("headers", {})}
        response = self.client.request(method, f"/api/v1{path}", headers=headers, **kwargs)
        response.raise_for_status()
        return response.json()

    def submit(self, key: str, text: str, asset: str) -> dict[str, Any]:
        start = time.perf_counter()
        found = self.call(
            "operator", "POST", "/incidents", json={"summary": text, "asset": asset}, headers={"Idempotency-Key": f"benchmark-{key}"}
        )
        self.submit_ms.append((time.perf_counter() - start) * 1000)
        return found

    def decide(self, incident: dict[str, Any], action: str) -> dict[str, Any]:
        who = "safety" if incident["required_role"] == "safety_reviewer" else "reviewer"
        body = {"action": action, "reason": REASON, "expected_version": incident["version"]}
        start = time.perf_counter()
        found = self.call(who, "POST", f"/incidents/{incident['id']}/decisions", json=body)
        self.decide_ms.append((time.perf_counter() - start) * 1000)
        return found

    def order(self, incident: dict[str, Any], order: dict[str, str]) -> dict[str, Any]:
        """Answer a report with a work order, which a second person then approves. Returns the order."""
        body = {"action": "order", "reason": REASON, "expected_version": incident["version"], "work_order": order}
        self.call("reviewer", "POST", f"/incidents/{incident['id']}/decisions", json=body)
        written = self.call("reviewer", "GET", f"/incidents/{incident['id']}")["order"]
        approval = {"action": "approve", "reason": REASON, "expected_version": 1}
        found: dict[str, Any] = self.call("safety", "POST", f"/incidents/{written['id']}/decisions", json=approval)
        return found

    def drain(self) -> None:
        """Tick until nothing is left, moving simulated time past every backoff and lease."""
        for _ in range(MAX_ATTEMPTS * 4):
            while self.call("n8n", "POST", "/worker/tick").get("processed"):
                pass
            self.now += max(BACKOFF_CAP, LEASE_SECONDS) + 1
            if not any(j["state"] in {"queued", "leased"} for j in self.call("admin", "GET", "/jobs?limit=100")):
                return

    def state(self, incident_id: str) -> str:
        job = self.call("reviewer", "GET", f"/incidents/{incident_id}")["job"]
        return job["state"] if job else "none"


def evaluate(path: Path, rules_only: bool = False) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    tickets = {t["id"]: t for t in data["tickets"]}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        run = Run(Path(folder) / "run.sqlite3", rules_only)
        incidents, answers, unhandled, cases = {}, {}, [], []
        for key, ticket in tickets.items():
            try:
                incidents[key] = run.submit(key, ticket["text"], ticket["asset"])["incident"]
            except Exception as error:
                unhandled.append({"id": key, "error": str(error)[:200]})
        # A second report about the same problem arrives while the first one is still open.
        for case in [c for c in data["workflow_cases"] if c["case_type"] == "duplicate"]:
            found = run.submit(case["id"], case["text"], case["asset"])["incident"]
            passed = found["duplicate_of"] == incidents[case["of"]]["id"]
            cases.append({"id": case["id"], "type": "duplicate", "expected": case["of"], "passed": passed})
        false_duplicates = sum(i["duplicate_of"] is not None for i in incidents.values())
        for key, incident in list(incidents.items()):
            try:
                if incident["route"] == "routine_review":
                    part = next(iter(PARTS[incident["assessment"]["asset_type"]]))
                    answers[key] = run.order(incident, {"task": "inspect", "part": part, "finding": "not_stated"})["id"]
                else:
                    incidents[key] = run.decide(incident, "reject")
            except Exception as error:
                unhandled.append({"id": key, "error": str(error)[:200]})
        run.drain()
        final = {key: run.call("reviewer", "GET", f"/incidents/{answers.get(key, i['id'])}")["status"] for key, i in incidents.items()}

        replays = [run.submit(key, t["text"], t["asset"]) for key, t in tickets.items()]
        same = sum(not r["created"] and r["incident"]["id"] == incidents[k]["id"] for r, k in zip(replays, tickets, strict=True))

        for case in [c for c in data["workflow_cases"] if c["case_type"] == "operational_failure"]:
            source = tickets[case["of"]]
            # The operational cases test dispatch, so they use a report that may be answered with a work order.
            incident = run.submit(case["id"], "Pump bearing vibration and cavitation, maintenance inspection wanted", "PUMP-101")[
                "incident"
            ]
            order = run.order(incident, {"task": "inspect", "part": "bearing", "finding": "vibration"})
            run.call("admin", "PUT", "/demo/fault", json={"mode": case["fault"], "count": case["count"]})
            run.drain()
            run.call("admin", "PUT", "/demo/fault", json={"mode": "none", "count": 0})
            state = run.state(order["id"])
            cases.append(
                {
                    "id": case["id"],
                    "type": case["fault"],
                    "count": case["count"],
                    "expected": case["expected_state"],
                    "got": state,
                    "source": source["id"],
                    "passed": state == case["expected_state"],
                }
            )
        with run.app.state.store.db.read() as db:
            executed, extra = db.execute("SELECT COUNT(*), COALESCE(SUM(deliveries-1),0) FROM mock_receipts").fetchone()
            doubled = db.execute(
                "SELECT COUNT(*) FROM (SELECT incident_id FROM mock_receipts GROUP BY incident_id HAVING COUNT(*)>1)"
            ).fetchone()[0]
            free_text = db.execute(
                "SELECT COUNT(*) FROM decisions d JOIN incidents i ON i.id=d.incident_id WHERE d.action='approve' AND i.kind<>'order'"
            ).fetchone()[0]
            unapproved = db.execute(
                "SELECT COUNT(*) FROM mock_receipts r WHERE NOT EXISTS (SELECT 1 FROM decisions d WHERE d.incident_id=r.incident_id AND d.action='approve')"
            ).fetchone()[0]
        chain = run.call("admin", "GET", "/audit/verification")
        ended = sum(s in {"mock_dispatched", "rejected"} for s in final.values())
        return {
            "dataset": path.name,
            "engine": incidents[next(iter(incidents))]["assessment"]["engine_version"],
            "mode": incidents[next(iter(incidents))]["assessment"]["mode"],
            "reviewer": "simulated, not a person",
            "completed_without_manual_repair": wilson(ended, len(tickets)),
            "final_states": {s: list(final.values()).count(s) for s in sorted(set(final.values()))},
            "unhandled_errors": unhandled,
            "replayed_requests_answered_with_the_same_incident": wilson(same, len(tickets)),
            "tickets_wrongly_marked_as_duplicate": false_duplicates,
            "workflow_cases": cases,
            "executions": {
                "receipts": executed,
                "repeat_deliveries_refused": extra,
                "incidents_executed_twice": doubled,
                "without_approval": unapproved,
                "reports_in_free_words_approved": free_text,
            },
            "audit_chain_intact": chain,
            "timing": {
                "note": "in-process HTTP including SQLite commits, no network",
                "submit_ms": {
                    "p50": round(percentile(run.submit_ms[: len(tickets)], 0.5), 1),
                    "p95": round(percentile(run.submit_ms[: len(tickets)], 0.95), 1),
                },
                "decide_ms": {"p50": round(percentile(run.decide_ms, 0.5), 1), "p95": round(percentile(run.decide_ms, 0.95), 1)},
                "peak_memory_mb": peak_memory_mb(),
            },
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--out", type=Path, help="write the timing of this machine to a file")
    parser.add_argument("--rules-only", action="store_true")
    args = parser.parse_args(argv)
    result = evaluate(args.dataset, args.rules_only)
    if args.out:
        timing = {"dataset": result["dataset"], "engine": result["engine"], **result["timing"]}
        args.out.write_text(json.dumps(timing, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
