"""Sustained load on the real server: its own process, real HTTP on localhost, real SQLite commits, the worker running.

Every client repeats: submit a report, read it, approve it if policy allows, now and then list the incidents. Afterwards the
database is checked: every approved job executed exactly once, nothing executed without approval, audit chain intact.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import platform
import socket
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

import httpx2

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
from industrial_ops.benchmark import percentile  # noqa: E402

PARTS = ("Pump bearing", "Gearbox", "Conveyor belt", "Fan motor", "Hydraulic seal", "Valve actuator", "Shaft coupling")
SIGNS = ("is getting louder", "vibrates more than last week", "runs warmer than usual", "drips slightly", "needs maintenance soon")


def server(database: str, port: int, stop, report) -> None:
    import uvicorn

    from industrial_ops.api import create_app
    from industrial_ops.config import Settings
    from industrial_ops.workflow_benchmark import peak_memory_mb

    settings = Settings(database=Path(database), worker_interval=0.05, requests_per_minute=10**9)
    running = uvicorn.Server(uvicorn.Config(create_app(settings), host="127.0.0.1", port=port, log_level="error", access_log=False))
    threading.Thread(target=lambda: (stop.wait(), setattr(running, "should_exit", True)), daemon=True).start()
    cpu = time.process_time()
    running.run()
    report.put({"cpu_seconds": time.process_time() - cpu, "peak_memory_mb": peak_memory_mb()})


def client(number: int, url: str, tokens: dict[str, str], until: float, out: list) -> None:
    with httpx2.Client(base_url=url, timeout=30) as http:

        def call(kind: str, who: str, method: str, path: str, **kwargs):
            headers = {"Authorization": f"Bearer {tokens[who]}", **kwargs.pop("headers", {})}
            start = time.perf_counter()
            try:
                r = http.request(method, f"/api/v1{path}", headers=headers, **kwargs)
                status, body = r.status_code, r.json()
            except Exception as error:
                status, body = type(error).__name__, {}
            out.append((kind, (time.perf_counter() - start) * 1000, status))
            return body

        n = 0
        while time.time() < until:
            n += 1
            text = f"{PARTS[n % 7]} {SIGNS[n % 5]}, measuring point {number}-{n}"
            new = call(
                "submit",
                "operator",
                "POST",
                "/incidents",
                json={"summary": text, "asset": "PUMP-101"},
                headers={"Idempotency-Key": f"load-{number:03}-{n:06}"},
            )
            incident = new.get("incident")
            if not incident:
                continue
            call("read", "reviewer", "GET", f"/incidents/{incident['id']}")
            if incident["orderable"]:
                order = {"task": "inspect", "part": "bearing", "finding": "vibration"}
                body = {"action": "order", "reason": "Load test order", "expected_version": incident["version"], "work_order": order}
                written = call("order", "reviewer", "POST", f"/incidents/{incident['id']}/decisions", json=body).get("order")
                if written:
                    body = {"action": "approve", "reason": "Load test approval", "expected_version": 1}
                    call("approve", "reviewer2", "POST", f"/incidents/{written['id']}/decisions", json=body)
            if n % 5 == 0:
                call("list", "reviewer", "GET", "/incidents?limit=50")


def run(clients: int, seconds: float) -> dict:
    from industrial_ops.auth import Auth
    from industrial_ops.database import Database
    from industrial_ops.store import Store

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        path = Path(folder) / "load.sqlite3"
        database = Database(path)
        database.migrate()
        auth, tokens = Auth(database, time.time), {}
        for name, role in {"operator": "operator", "reviewer": "reviewer", "reviewer2": "reviewer"}.items():
            auth.create_user(name, role)
            tokens[name] = auth.create_token(name, "load test")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        stop, report = multiprocessing.Event(), multiprocessing.Queue()
        process = multiprocessing.Process(target=server, args=(str(path), port, stop, report))
        process.start()
        url = f"http://127.0.0.1:{port}"
        for _ in range(300):
            try:
                ready = httpx2.get(f"{url}/health/ready", timeout=2).json()
                break
            except httpx2.HTTPError:
                time.sleep(0.1)
        else:
            raise SystemExit("server did not start")
        calls: list = []
        start = time.time()
        threads = [threading.Thread(target=client, args=(i, url, tokens, start + seconds, calls)) for i in range(clients)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        elapsed = time.time() - start
        waiting = time.time() + 60
        store = Store(database, time.time)
        while time.time() < waiting and (store.jobs("queued") or store.jobs("leased")):
            time.sleep(0.2)
        drained = time.time() - start - elapsed
        stop.set()
        used = report.get(timeout=30)
        process.join(30)
        with database.read() as db:
            count = lambda q: db.execute(q).fetchone()[0]  # noqa: E731
            checks = {
                "approved": count("SELECT COUNT(*) FROM decisions WHERE action='approve'"),
                "executed": count("SELECT COUNT(*) FROM mock_receipts"),
                "executed_twice": count("SELECT COUNT(*) FROM (SELECT 1 FROM mock_receipts GROUP BY incident_id HAVING COUNT(*)>1)"),
                "without_approval": count(
                    "SELECT COUNT(*) FROM mock_receipts r WHERE NOT EXISTS (SELECT 1 FROM decisions d WHERE d.incident_id=r.incident_id AND d.action='approve')"
                ),
                "audit_intact": store.verify_audit()["intact"],
            }
        kinds = {}
        for kind in ("submit", "read", "order", "approve", "list"):
            times = [ms for k, ms, _ in calls if k == kind]
            if times:
                kinds[kind] = {"requests": len(times)} | {f"p{int(q * 100)}_ms": round(percentile(times, q), 1) for q in (0.5, 0.95, 0.99)}
        bad = Counter(str(status) for *_, status in calls if status not in (200, 201))
        return {
            "clients": clients,
            "seconds": round(elapsed, 1),
            "approvals": ready["approvals"],
            "requests": len(calls),
            "requests_per_second": round(len(calls) / elapsed, 1),
            "incidents_per_second": round(kinds["submit"]["requests"] / elapsed, 1),
            "errors": sum(bad.values()),
            "errors_by_status": dict(bad),
            "latency": kinds,
            "seconds_until_queue_empty": round(drained, 1),
            "server_cpu_cores_used": round(used["cpu_seconds"] / (elapsed + drained), 2),
            "server_peak_memory_mb": used["peak_memory_mb"],
            "checks": checks,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clients", type=int, nargs="+", default=[1, 4, 16])
    parser.add_argument("--seconds", type=float, default=20)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    from industrial_ops.pipeline import ENGINE_VERSION

    machine = {"system": f"{platform.system()} {platform.release()}", "python": platform.python_version(), "logical_cpus": os.cpu_count()}
    result = {"note": "One machine, server and clients on it. No network.", "engine": ENGINE_VERSION, "machine": machine}
    result["runs"] = [run(n, args.seconds) for n in args.clients]
    text = json.dumps(result, indent=1) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8", newline="\n")
    print(text)
    return int(
        any(
            c["executed"] != c["approved"] or c["executed_twice"] or c["without_approval"] or not c["audit_intact"]
            for c in (r["checks"] for r in result["runs"])
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
