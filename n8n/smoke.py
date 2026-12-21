"""Check a running service with a running n8n, for example the Compose setup.

python n8n/smoke.py credentials.json
"""

import json
import sys
import time
from pathlib import Path

from run_local import API, N8N, call, login, wait_for


def check(secret):
    hook, allowed = f"{N8N}/webhook/industrial-incident", {"X-Webhook-Secret": secret["n8n_webhook_secret"]}
    wait_for("the service", lambda: call("GET", f"{API}/health/ready")[0] == 200, 120)
    wait_for("the published webhook", lambda: call("POST", hook, {}, allowed)[0] == 400, 120)
    assert call("POST", hook, {}, {})[0] == 403
    status, sent = call("POST", hook, {"asset": "PUMP-101", "summary": "Bearing vibration on the centrifugal pump is increasing"}, allowed)
    assert status == 202, (status, sent)
    reviewer, url = login(secret, "reviewer"), f"{API}/api/v1/incidents/{sent['incident_id']}"
    time.sleep(5)
    incident = call("GET", url, headers=reviewer)[1]
    assert incident["status"] == "pending_review", "nothing may move without a person"
    body = {"action": "approve", "reason": "Smoke test decision by a test identity", "expected_version": incident["version"]}
    assert call("POST", f"{url}/decisions", body, reviewer)[0] == 200
    wait_for("mock dispatch", lambda: call("GET", url, headers=reviewer)[1]["status"] == "mock_dispatched", 60)
    # The last trace proves that the workflow itself saw the result.
    wait_for(
        "the end of the workflow",
        lambda: [r["event"] for r in call("GET", f"{url}/audit", headers=reviewer)[1]].count("workflow.trace") == 2,
        60,
    )
    print(f"ok: n8n execution {sent['execution_id']} reached mock dispatch after a human decision")


if __name__ == "__main__":
    check(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
