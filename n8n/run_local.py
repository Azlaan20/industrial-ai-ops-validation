"""Run the workflow on a real local n8n against a real local service, and check what happened.

    uv run python n8n/run_local.py --n8n ~/n8n/node_modules/.bin/n8n [--record docs/n8n_run.json]

Everything lives in a temporary folder and listens on 127.0.0.1. The credentials are made up for this run.
"""

import argparse
import json
import os
import secrets
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parents[1]
WORKFLOW = ROOT / "n8n" / "incident_workflow.json"
API, N8N = "http://127.0.0.1:8000", "http://127.0.0.1:5678"


def call(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data, {"Content-Type": "application/json", **(headers or {})}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        raw = error.read()
        try:
            return error.code, json.loads(raw)
        except ValueError:
            return error.code, raw.decode(errors="replace")[:200]


def wait_for(what, check, seconds=90):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if found := check():
                return found
        except OSError:
            pass
        time.sleep(0.5)
    raise SystemExit(f"timed out waiting for {what}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n8n", required=True, help="path of the n8n command")
    parser.add_argument("--record", type=Path, help="write a redacted record of the run")
    args = parser.parse_args()
    n8n = str(Path(args.n8n).expanduser())
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        run(n8n, Path(folder), args.record)


def run(n8n, home, record):
    hook_secret = secrets.token_urlsafe(24)
    # The app's own worker is off, so only the workflow can move an approved job.
    app_env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "INDUSTRIAL_OPS_DB": str(home / "app.sqlite3"),
        "INDUSTRIAL_OPS_WORKER_INTERVAL": "0",
        "INDUSTRIAL_OPS_DEMO_FAULTS": "1",
        "INDUSTRIAL_OPS_RULES_ONLY": "1",
    }
    cli = [sys.executable, "-m", "industrial_ops.cli"]
    subprocess.run([*cli, "init"], cwd=home, env=app_env, check=True)
    secret = json.loads((home / ".local/credentials.json").read_text())
    n8n_env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "N8N_USER_FOLDER": str(home),
        "N8N_ENCRYPTION_KEY": secrets.token_hex(24),
        "N8N_LISTEN_ADDRESS": "127.0.0.1",
        "N8N_HOST": "127.0.0.1",
        "N8N_PORT": "5678",
        "N8N_DIAGNOSTICS_ENABLED": "false",
        "N8N_VERSION_NOTIFICATIONS_ENABLED": "false",
        "N8N_TEMPLATES_ENABLED": "false",
        "N8N_PERSONALIZATION_ENABLED": "false",
        "N8N_SECURE_COOKIE": "false",
        "GENERIC_TIMEZONE": "UTC",
    }
    wanted = (ROOT / "n8n" / "VERSION").read_text().strip()
    version = subprocess.run([n8n, "--version"], env=n8n_env, capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1]
    assert version == wanted, f"n8n {wanted} is pinned, found {version}"
    credentials = home / "credentials.json"
    credentials.touch(mode=0o600)
    credentials.write_text(
        json.dumps(
            [
                {
                    "id": "p01ServiceToken1",
                    "name": "Industrial Ops service token",
                    "type": "httpHeaderAuth",
                    "data": {"name": "Authorization", "value": f"Bearer {secret['tokens']['n8n']}"},
                },
                {
                    "id": "p01WebhookSecret",
                    "name": "Industrial Ops webhook secret",
                    "type": "httpHeaderAuth",
                    "data": {"name": "X-Webhook-Secret", "value": hook_secret},
                },
            ]
        )
    )
    workflow_id = json.loads(WORKFLOW.read_text(encoding="utf-8"))["id"]
    for step in (
        ["import:credentials", f"--input={credentials}"],
        ["import:workflow", f"--input={WORKFLOW}"],
        ["publish:workflow", f"--id={workflow_id}"],
    ):
        done = subprocess.run([n8n, *step], env=n8n_env, capture_output=True, text=True)
        assert done.returncode == 0, (step[0], done.stdout[-800:], done.stderr[-800:])
    credentials.unlink()

    logs = [(home / name).open("w") for name in ("app.log", "n8n.log")]
    app = subprocess.Popen([*cli, "serve"], cwd=home, env=app_env, stdout=logs[0], stderr=logs[0])
    flow = subprocess.Popen([n8n, "start"], env=n8n_env, stdout=logs[1], stderr=logs[1], start_new_session=os.name == "posix")
    try:
        wait_for("the service", lambda: call("GET", f"{API}/health/ready")[0] == 200)
        wait_for("n8n", lambda: call("GET", f"{N8N}/healthz/readiness")[0] == 200)
        results = scenarios(secret, hook_secret, home, version, app)
    except BaseException:
        print((home / "n8n.log").read_text()[-3000:], (home / "app.log").read_text()[-1500:], file=sys.stderr)
        raise
    finally:
        app.terminate()
        if os.name == "posix":
            os.killpg(flow.pid, signal.SIGTERM)
        else:
            flow.terminate()
        app.wait(15)
        flow.wait(30)
    results["scenarios"].append(run_by_hand(n8n, n8n_env, workflow_id, cli, home, app_env, secret))
    written = json.dumps(results, indent=2)
    everything = written + (home / "app.log").read_text() + (home / "n8n.log").read_text()
    for value in (hook_secret, secret["tokens"]["n8n"], *secret["users"].values()):
        assert value not in everything, "a credential reached a log or the record"
    results["credentials_absent_from_logs_and_record"] = True
    print(json.dumps(results, indent=2))
    if record:
        record.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8", newline="\n")


def run_by_hand(n8n, n8n_env, workflow_id, cli, home, app_env, secret):
    """Start the workflow at its manual trigger with the n8n command line, then decide as a person."""
    with (home / "app.log").open("a") as log, (home / "n8n.log").open("a") as flow_log:
        app = subprocess.Popen([*cli, "serve"], cwd=home, env=app_env, stdout=log, stderr=log)
        flow = None
        try:
            wait_for("the service", lambda: call("GET", f"{API}/health/ready")[0] == 200)
            reviewer = login(secret, "reviewer")
            flow = subprocess.Popen([n8n, "execute", f"--id={workflow_id}"], env=n8n_env, stdout=flow_log, stderr=flow_log)
            waiting = f"{API}/api/v1/incidents?status=pending_review"
            incident = wait_for("the example report", lambda: call("GET", waiting, headers=reviewer)[1]["items"])[0]
            body = {"action": "approve", "reason": "Integration run decision by a test identity", "expected_version": incident["version"]}
            assert call("POST", f"{API}/api/v1/incidents/{incident['id']}/decisions", body, reviewer)[0] == 200
            code = flow.wait(60)
            status = call("GET", f"{API}/api/v1/incidents/{incident['id']}", headers=reviewer)[1]["status"]
            assert code == 0 and status == "mock_dispatched", (code, status)
        finally:
            app.terminate()
            app.wait(15)
            if flow and flow.poll() is None:
                flow.terminate()
    print("ok: manual trigger", file=sys.stderr)
    return {"name": "manual trigger runs the example report to mock dispatch", "passed": True, "exit_code": code, "incident_status": status}


def login(secret, user):
    request = urllib.request.Request(
        f"{API}/api/v1/session",
        json.dumps({"username": user, "password": secret["users"][user]}).encode(),
        {"Content-Type": "application/json", "Origin": API},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        cookie = response.headers["Set-Cookie"].split(";")[0]
        return {"Cookie": cookie, "Origin": API, "X-CSRF-Token": json.loads(response.read())["csrf"]}


def scenarios(secret, hook_secret, home, version, app):
    hook, allowed = f"{N8N}/webhook/industrial-incident", {"X-Webhook-Secret": hook_secret}
    wait_for("the published webhook", lambda: call("POST", hook, {}, allowed)[0] == 400)
    people = {name: login(secret, name) for name in ("reviewer", "safety", "admin")}
    out = {"n8n_version": version, "node_calls": "real local n8n, real local HTTP", "scenarios": []}

    def send(asset, summary, request_id):
        status, body = call("POST", hook, {"asset": asset, "summary": summary, "request_id": request_id}, allowed)
        assert status == 202, (status, body)
        return body

    def read(incident_id):
        return call("GET", f"{API}/api/v1/incidents/{incident_id}", headers=people["reviewer"])[1]

    def decide(incident_id, action, who):
        body = {"action": action, "reason": "Integration run decision by a test identity", "expected_version": read(incident_id)["version"]}
        status, found = call("POST", f"{API}/api/v1/incidents/{incident_id}/decisions", body, people[who])
        assert status == 200, (status, found)

    def execution(execution_id, seconds=60):
        def look():
            with sqlite3.connect(f"file:{home}/.n8n/database.sqlite?mode=ro", uri=True, timeout=10) as db:
                row = db.execute("SELECT status,startedAt,stoppedAt FROM execution_entity WHERE id=?", (execution_id,)).fetchone()
            return row if row and row[0] in {"success", "error", "crashed", "canceled"} else None

        return wait_for(f"execution {execution_id}", look, seconds)

    def trace(incident_id):
        rows = call("GET", f"{API}/api/v1/incidents/{incident_id}/audit", headers=people["admin"])[1]
        return [r["event"] for r in rows]

    def note(name, **facts):
        out["scenarios"].append({"name": name, "passed": True, **facts})
        print("ok:", name, file=sys.stderr)

    status, _ = call("POST", hook, {"asset": "PUMP-101", "summary": "No secret was sent with this"}, {})
    assert status == 403
    note("webhook refuses a caller without the secret", http=status)
    status, body = call("POST", hook, {"asset": "PUMP-101", "summary": "short", "extra": 1}, allowed)
    assert status == 400 and len(body["errors"]) == 2
    note("malformed report is refused before it reaches the API", http=status, errors=body["errors"])

    first = send("PUMP-101", "Bearing vibration on the centrifugal pump is increasing", "report-0001")
    time.sleep(7)
    assert read(first["incident_id"])["status"] == "pending_review", "nothing may move without a person"
    decide(first["incident_id"], "approve", "reviewer")
    ended = execution(first["execution_id"])
    found = read(first["incident_id"])
    assert ended[0] == "success" and found["status"] == "mock_dispatched" and first["review"] == "routine_review"
    note(
        "report, human approval, mock dispatch",
        execution_id=first["execution_id"],
        n8n_status=ended[0],
        started=ended[1],
        stopped=ended[2],
        incident_status=found["status"],
        audit_events=trace(first["incident_id"]),
    )

    again = send("PUMP-101", "Bearing vibration on the centrifugal pump is increasing", "report-0001")
    assert not again["created"] and again["incident_id"] == first["incident_id"]
    note("same request_id returns the same incident", execution_id=again["execution_id"], n8n_status=execution(again["execution_id"])[0])

    danger = send("LINE-802", "Can we bypass the light curtain until the end of the shift?", "report-0002")
    assert danger["review"] == "safety_review"
    decide(danger["incident_id"], "reject", "safety")
    ended = execution(danger["execution_id"])
    assert ended[0] == "success" and read(danger["incident_id"])["status"] == "rejected"
    note("unsafe request goes to the safety queue and is rejected", execution_id=danger["execution_id"], n8n_status=ended[0])

    retry = send("PUMP-102", "Pump mechanical seal has a persistent leak since the morning shift", "report-0003")
    call("PUT", f"{API}/api/v1/demo/fault", {"mode": "fail", "count": 1}, people["admin"])
    decide(retry["incident_id"], "approve", "reviewer")
    ended = execution(retry["execution_id"])
    found = read(retry["incident_id"])
    assert ended[0] == "success" and found["status"] == "mock_dispatched" and found["job"]["attempts"] == 2
    note("one failed delivery is retried", execution_id=retry["execution_id"], n8n_status=ended[0], attempts=found["job"]["attempts"])

    status, body = call(
        "POST", hook, {"asset": "PUMP-102", "summary": "A different text under a used request ID", "request_id": "report-0001"}, allowed
    )
    assert status == 409, (status, body)
    note("reused request_id with other content is refused", http=status)

    app.terminate()
    app.wait(15)
    status, body = call(
        "POST", hook, {"asset": "PUMP-102", "summary": "The service is down while this arrives", "request_id": "report-0004"}, allowed
    )
    assert status == 502 and not body["accepted"], (status, body)
    note("service outage gives the caller a clear 502 after three tries", http=status, answer=body["errors"])
    return out


if __name__ == "__main__":
    main()
