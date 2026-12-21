"""Offline deterministic classification and retrieval comparison on labeled synthetic tickets."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
from statistics import median
from time import perf_counter

from .engine import baseline, load_manuals, triage

CLASSES = ("maintenance", "quality", "safety", "unknown")


def macro_f1(rows: list[dict], key: str) -> float:
    scores = []
    for c in CLASSES:
        tp = sum(r["label"] == c and r[key] == c for r in rows)
        fp = sum(r["label"] != c and r[key] == c for r in rows)
        fn = sum(r["label"] == c and r[key] != c for r in rows)
        scores.append((2 * tp / (2 * tp + fp + fn)) if (2 * tp + fp + fn) else 0.0)
    return round(sum(scores) / len(scores), 4)


def evaluate(input_file: str | Path | None = None) -> dict:
    root = Path(__file__).resolve().parents[1]
    path = Path(input_file) if input_file else root / "fixtures" / "labeled_tickets.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    manuals = load_manuals()
    results = []
    timings = []
    for row in data:
        start = perf_counter()
        found = triage(row["text"], manuals)
        timings.append((perf_counter() - start) * 1000)
        results.append({"label": row["label"], "prediction": found.category, "baseline": baseline(row["text"]),
                        "needs_review": found.status == "pending_review", "reference": row["source_id"],
                        "sources": [c["source_id"] for c in found.citations]})
    abstentions = [r for r in results if r["needs_review"]]
    precision = sum(r["label"] == "unknown" or r["label"] == "safety" for r in abstentions) / len(abstentions) if abstentions else None
    eligible = [r for r in results if r["reference"] is not None]
    return {
        "fixture_count": len(results), "label_counts": dict(Counter(r["label"] for r in results)),
        "macro_f1": macro_f1(results, "prediction"),
        "baseline_macro_f1": macro_f1(results, "baseline"),
        "retrieval_recall_at_3": round(sum(r["reference"] in r["sources"] for r in eligible) / len(eligible), 4) if eligible else None,
        "abstention_precision_safety_or_unknown": round(precision, 4) if precision is not None else None,
        "review_rate": round(len(abstentions) / len(results), 4),
        "latency_ms_p50_local": round(median(timings), 3),
        "latency_ms_p95_local": round(sorted(timings)[min(len(timings)-1, int(.95*len(timings)))], 3),
        "api_llm_cost_usd": 0,
        "limitations": ["Fully synthetic labeled fixtures", "Heuristic confidence is not calibrated", "Local single-process latency is not server throughput", "Retrieval is lexical rather than semantic", "Abstention precision defines positives as safety or unknown; low-confidence ordinary tickets also trigger review"]
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
