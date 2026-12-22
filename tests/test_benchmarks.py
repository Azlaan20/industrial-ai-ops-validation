"""The measuring tools themselves."""

import json
from pathlib import Path

import pytest

from industrial_ops import benchmark, workflow_benchmark

ROOT = Path(__file__).parents[1]
HOLDOUT = ROOT / "evaluation" / "holdout_3.json"


def test_wilson_interval_and_macro_f1_against_known_values():
    found = benchmark.wilson(8, 10)
    assert found["ci95"] == pytest.approx([0.4902, 0.9433], abs=1e-3)
    report = benchmark.classification_report(["safety", "safety", "quality", "unknown"], ["safety", "quality", "quality", "unknown"])
    assert report["accuracy"]["value"] == 0.75 if isinstance(report["accuracy"], dict) else report["accuracy"] == 0.75


def test_whole_workflow_ends_every_incident_without_unapproved_or_double_execution():
    result = workflow_benchmark.evaluate(HOLDOUT, rules_only=True)
    assert result["completed_without_manual_repair"]["value"] == 1.0 and result["unhandled_errors"] == []
    assert result["executions"]["incidents_executed_twice"] == result["executions"]["without_approval"] == 0
    assert all(c["passed"] for c in result["workflow_cases"]) and result["audit_chain_intact"]["intact"]


def test_benchmark_is_deterministic_and_reports_a_changed_result(tmp_path, capsys):
    args = ["--dataset", str(HOLDOUT), "--rules-only", "--repetitions", "1"]
    assert benchmark.main([*args, "--out", str(tmp_path / "first")]) == 0
    recorded = tmp_path / "first.json"
    assert benchmark.main([*args, "--check-against", str(recorded)]) == 0
    changed = json.loads(recorded.read_text(encoding="utf-8")) | {"extra": 1}
    recorded.write_text(json.dumps(changed), encoding="utf-8")
    assert benchmark.main([*args, "--check-against", str(recorded)]) == 1
    capsys.readouterr()


def test_zero_repetitions_time_the_scoring_pass():
    timing = benchmark.evaluate(HOLDOUT, repetitions=0)[1]
    assert timing["samples"] == 69 and timing["p50_ms"] > 0


def test_recorded_final_score_is_the_one_from_before_the_last_fix():
    """The published score must stay the first one. It belongs to engine 2.1.0, not to the current code."""
    final = json.loads((ROOT / "evaluation/results/holdout_3_final.json").read_text(encoding="utf-8"))
    assert final["system"]["classification"]["macro_f1"] == 0.8487
    current = json.loads((ROOT / "evaluation/results/holdout_3_current.json").read_text(encoding="utf-8"))
    assert "Not a holdout score" in current["note"]
