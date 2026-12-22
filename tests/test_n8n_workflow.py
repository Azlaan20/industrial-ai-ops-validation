"""Static checks of the n8n workflow file. n8n/run_local.py runs it on a real n8n."""

import json
import re
from pathlib import Path

from industrial_ops import cli
from industrial_ops.config import Settings

ROOT = Path(__file__).parents[1]
RAW = (ROOT / "n8n" / "incident_workflow.json").read_text(encoding="utf-8")
FLOW = json.loads(RAW)
NODES = {n["name"]: n for n in FLOW["nodes"]}


def urls():
    return [n["parameters"]["url"] for n in NODES.values() if n["type"].endswith("httpRequest")]


def test_every_connection_ends_at_a_node_and_every_node_is_reachable():
    reached, queue = set(), ["Report webhook", "Run by hand"]
    while queue:
        name = queue.pop()
        assert name in NODES
        if name not in reached:
            reached.add(name)
            queue += [link["node"] for output in FLOW["connections"].get(name, {"main": []})["main"] for link in output]
    assert reached == set(NODES)


def test_it_only_talks_to_the_local_api_and_cannot_decide(plant):
    assert urls() and all(u.lstrip("=").startswith("http://127.0.0.1:8000/api/v1/") for u in urls())
    assert "/decisions" not in RAW
    incident = plant.incident()
    assert plant.decide(incident, who="n8n").status_code == 403


def test_credentials_are_references_without_values():
    used = [c for n in NODES.values() for c in n.get("credentials", {}).values()]
    assert used and all(set(c) == {"id", "name"} for c in used)
    assert not re.search(r"Bearer|password|token\W+[A-Za-z0-9_-]{20,}", RAW)
    assert NODES["Report webhook"]["parameters"]["authentication"] == "headerAuth"
    assert FLOW["pinData"] == {}


def test_no_node_can_run_commands_or_reach_other_services():
    allowed = {"webhook", "manualTrigger", "code", "if", "switch", "httpRequest", "respondToWebhook", "wait", "noOp", "stopAndError"}
    assert {n["type"].removeprefix("n8n-nodes-base.") for n in NODES.values()} <= allowed


def test_every_request_has_a_timeout_retries_and_an_error_path():
    for name, node in NODES.items():
        if node["type"].endswith("httpRequest"):
            assert node["retryOnFail"] and node["maxTries"] == 3 and node["parameters"]["options"]["timeout"] == 15000
            if node["onError"] == "continueErrorOutput":
                assert FLOW["connections"][name]["main"][1], f"{name} has no error path"


def test_workflow_knows_exactly_the_statuses_of_the_database(plant):
    with plant.store.db.read() as db:
        schema = db.execute("SELECT sql FROM sqlite_master WHERE name='incidents'").fetchone()[0]
    stored = set(re.findall(r"'(\w+)'", re.search(r"status TEXT NOT NULL CHECK\s*\(status IN\s*\(([^)]*)\)", schema)[1]))
    steps = re.search(r"const steps = \{([^}]*)\}", NODES["Choose next step"]["parameters"]["jsCode"])[1]
    assert set(re.findall(r"(\w+):", steps)) == stored


def test_version_is_pinned():
    assert re.fullmatch(r"\d+\.\d+\.\d+", (ROOT / "n8n" / "VERSION").read_text().strip())


def test_init_writes_exactly_the_credentials_the_workflow_refers_to(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cli.init(Settings(database=tmp_path / "x.sqlite3"))
    written = {(c["id"], c["name"]) for c in json.loads((tmp_path / ".local/n8n_credentials.json").read_text())}
    assert written == {(c["id"], c["name"]) for n in NODES.values() for c in n.get("credentials", {}).values()}
