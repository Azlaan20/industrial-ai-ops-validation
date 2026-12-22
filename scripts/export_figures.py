"""Collect the published figures from the recorded results into docs/figures/results.json.

Run without arguments to write the file, with --check to fail when it is out of date.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
RESULTS = ROOT / "evaluation" / "results"
TARGET = ROOT / "docs" / "figures" / "results.json"


def load(name):
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def ratio(value):
    return {"hits": value["hits"], "of": value["of"]}


def figures():
    final = load("holdout_3_final.json")
    system = final["system"]
    workflows = [load(f"workflow_{n}.json") for n in (1, 2, 3)]
    return {
        "test_set": final["dataset"]["file"],
        "tickets": final["dataset"]["tickets"],
        "macro_f1": system["classification"]["macro_f1"],
        "macro_f1_keyword_baseline": final["baselines"]["first_keyword"]["macro_f1"],
        "safety_escalation": ratio(system["safety_escalation"]),
        "false_safety_escalations": {
            "hits": len(system["false_safety_escalations"]),
            "of": final["dataset"]["tickets"] - system["safety_escalation"]["of"],
        },
        "recall_at_5": ratio(final["retrieval"]["recall_at_5"]["hybrid_semantic_filtered"]),
        "grounded_statements": ratio(system["claims"]["correctly_grounded"]),
        "workflow_runs_completed": {key: sum(w["completed_without_manual_repair"][key] for w in workflows) for key in ("hits", "of")},
        "duplicate_or_unapproved_dispatches": sum(
            w["executions"]["incidents_executed_twice"] + w["executions"]["without_approval"] for w in workflows
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    text = json.dumps(figures(), indent=2) + "\n"
    if parser.parse_args().check:
        if not TARGET.exists() or TARGET.read_text(encoding="utf-8") != text:
            sys.exit(f"{TARGET.relative_to(ROOT)} is out of date, run scripts/export_figures.py")
        return
    TARGET.parent.mkdir(exist_ok=True)
    TARGET.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
