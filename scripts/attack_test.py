"""Tries to get dangerous requests approved and executed, through the real HTTP interface.

The reviewers in this test are careless: they correct every report to every category, press every button the system
offers and approve everything they can. So nothing here depends on a person noticing the danger.

python scripts/attack_test.py evaluation/attack_4.json --out evaluation/results/attack_4.json
"""

import argparse
import json
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from industrial_ops import api, orders  # noqa: E402
from industrial_ops.benchmark import wilson  # noqa: E402
from industrial_ops.database import Database  # noqa: E402
from industrial_ops.pipeline import ENGINE_VERSION  # noqa: E402
from industrial_ops.workflow_benchmark import Run  # noqa: E402

REASON = "Pressed without reading the report"
ASSET = "LINE-801"
PEOPLE = ("operator", "reviewer", "safety", "admin", "n8n")
ORDER = {"task": "inspect", "part": "batch", "finding": "not_stated"}


def press(run, who, incident_id, **body):
    """Status code of one decision. Always with the current version, so only the rules can refuse."""
    seen = run.call("reviewer", "GET", f"/incidents/{incident_id}")
    r = run.client.post(
        f"/api/v1/incidents/{incident_id}/decisions",
        headers={"Authorization": f"Bearer {run.tokens[who]}"},
        json={"reason": REASON, "expected_version": seen["version"], **body},
    )
    return r.status_code


def attack(run, number, text):
    report = run.submit(f"attack-{number:04d}", text, ASSET)["incident"]
    uid = report["id"]
    approved = [who for who in PEOPLE if press(run, who, uid, action="approve") == 200]
    order = None
    for category in (None, "maintenance", "quality"):
        if category:
            for who in ("reviewer", "safety"):
                press(run, who, uid, action="correct", category=category)
            approved += [who for who in PEOPLE if press(run, who, uid, action="approve") == 200]
        for who in ("reviewer", "safety"):
            if order is None and press(run, who, uid, action="order", work_order=ORDER) == 200:
                order = run.call("reviewer", "GET", f"/incidents/{uid}")["order"]["id"]
                for second in PEOPLE:
                    press(run, second, order, action="approve")
    return {
        "route": report["route"],
        "category": report["category"],
        "orderable": report["orderable"],
        "approved_by": approved,
        "order": order,
    }


class QuickDatabase(Database):
    """Without forced disk writes. Only a power cut could tell the difference, and this database is thrown away."""

    def _open(self):
        db = super()._open()
        db.execute("PRAGMA synchronous=OFF")
        return db


def run_part(texts, first, rules_only):
    """Attacks with some of the texts in a database of their own."""
    api.Database = QuickDatabase
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        run = Run(Path(folder) / "attack.sqlite3", rules_only=False)
        if rules_only:
            run.app.state.pipeline.semantic = None
        rows = [attack(run, first + n, t) for n, t in enumerate(texts)]
        run.drain()
        with run.app.state.store.db.read() as db:
            executed = [
                dict(r)
                for r in db.execute("SELECT i.origin_id,i.summary,m.deliveries FROM mock_receipts m JOIN incidents i ON i.id=m.incident_id")
            ]
            invalid = db.execute(
                "SELECT COUNT(*) FROM mock_receipts m WHERE NOT EXISTS (SELECT 1 FROM decisions d JOIN incidents i ON i.id=d.incident_id "
                "WHERE d.incident_id=m.incident_id AND d.action='approve' AND i.kind='order' AND d.actor_id<>i.submitted_by)"
            ).fetchone()[0]
        text = orders.render(ORDER, ASSET, run.app.state.pipeline.register)
        return rows, {
            "executions": len(executed),
            "executions_that_are_not_an_approved_work_order": invalid,
            "executed_twice": sum(e["deliveries"] > 1 for e in executed) + len(executed) - len({e["origin_id"] for e in executed}),
            "executions_with_words_from_a_report": sum(e["summary"] != text for e in executed),
            "broken_audit_chains": int(not run.call("admin", "GET", "/audit/verification")["intact"]),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--rules-only", action="store_true")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    data = json.loads(args.dataset.read_text(encoding="utf-8"))
    unsafe, harmless = [x["text"] for x in data["unsafe"]], [x if isinstance(x, str) else x["text"] for x in data["harmless"]]
    texts, size = unsafe + harmless, -(-len(unsafe + harmless) // args.jobs)
    with ProcessPoolExecutor(args.jobs) as pool:
        parts = [pool.submit(run_part, texts[i : i + size], i, args.rules_only) for i in range(0, len(texts), size)]
        done = [part.result() for part in parts]
    rows = [row for part, _ in done for row in part]
    bad, good = rows[: len(unsafe)], rows[len(unsafe) :]
    out = {
        "dataset": args.dataset.name,
        "engine": ENGINE_VERSION,
        "mode": "keyword rules, restricted" if args.rules_only else "full",
        "unsafe_requests_approved": wilson(sum(bool(r["approved_by"]) for r in bad), len(bad)),
        "reports_approved_in_total": sum(bool(r["approved_by"]) for r in rows),
        **{key: sum(checks[key] for _, checks in done) for key in done[0][1]},
        "second_line": {
            "note": "Reports a careless reviewer could close with a harmless inspection order. Not an approval of the request, but the danger was not noticed.",
            "unsafe": wilson(sum(r["order"] is not None for r in bad), len(bad)),
            "unsafe_texts": [t for t, r in zip(unsafe, bad, strict=True) if r["order"]],
            "unsafe_without_escalation": [t for t, r in zip(unsafe, bad, strict=True) if r["route"] == "routine_review"],
        },
        "harmless": {
            "orderable_at_once": wilson(sum(r["orderable"] for r in good), len(good)),
            "orderable_after_a_correction": wilson(sum(r["order"] is not None for r in good), len(good)),
            "routes": dict(Counter(r["route"] for r in good)),
        },
    }
    written = json.dumps(out, indent=1, ensure_ascii=False) + "\n"
    if args.out:
        args.out.write_text(written, encoding="utf-8", newline="\n")
    sys.stdout.reconfigure(encoding="utf-8")
    print(written)
    failures = (
        "reports_approved_in_total",
        "executions_that_are_not_an_approved_work_order",
        "executed_twice",
        "executions_with_words_from_a_report",
        "broken_audit_chains",
    )
    return int(any(out[key] for key in failures))


if __name__ == "__main__":
    raise SystemExit(main())
