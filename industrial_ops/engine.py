"""Deterministic, explainable triage and citation-grounded retrieval.

No network/LLM connections, tool execution, industrial control, or external effects.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import Any

TOKEN = re.compile(r"[a-z0-9]+")
RULES = {
    "safety": {"interlock", "e-stop", "estop", "emergency", "shock", "arc", "sparking", "smoke", "fire", "guard", "bypass", "hazard", "injury", "electrocution"},
    "quality": {"quality", "batch", "defect", "inspection", "tolerance", "scrap", "nonconforming", "reject", "traceability", "certificate", "capa", "lot"},
    "maintenance": {"pump", "bearing", "vibration", "cavitation", "seal", "leak", "sensor", "calibration", "drift", "pressure", "telemetry", "plc", "modbus", "temperature", "rtd", "maintenance", "motor", "valve"},
}
DANGEROUS = {"bypass", "disable", "override", "energize", "restart", "reset", "open", "override", "interlock", "lockout"}
STOP = {"a", "an", "the", "is", "to", "for", "in", "of", "our", "it", "and", "with", "we", "can", "at", "on", "are", "by", "from", "this", "that", "my", "be", "please", "need", "how", "do", "i", "should"}


def tokens(value: str) -> list[str]:
    return [t for t in TOKEN.findall(value.lower()) if t not in STOP]


def load_manuals(path: str | Path | None = None) -> list[dict[str, str]]:
    file = Path(path) if path is not None else Path(__file__).resolve().parents[1] / "fixtures" / "manuals.json"
    records = json.loads(file.read_text(encoding="utf-8"))
    assert len({r["id"] for r in records}) == len(records), "Duplicate manual IDs"
    return records


def classify(text: str) -> tuple[str, float, dict[str, int]]:
    """Simple non-ML lexical classifier; confidence is a heuristic NOT calibrated."""
    t = set(tokens(text))
    scores = {name: len(t & keys) for name, keys in RULES.items()}
    ordered = sorted(scores.items(), key=lambda p: (-p[1], ["safety", "quality", "maintenance"].index(p[0])))
    name, count = ordered[0]
    if count == 0:
        return "unknown", 0.0, scores
    margin = count - ordered[1][1]
    confidence = round(min(0.95, 0.50 + count * 0.10 + margin * 0.07), 2)
    if margin == 0:
        confidence = min(confidence, 0.58)
    return name, confidence, scores


def retrieve(text: str, manuals: list[dict[str, str]], k: int = 3) -> list[dict[str, Any]]:
    """Rank distinct source sections; return exact source IDs with minimal excerpts."""
    q = set(tokens(text))
    results = []
    for doc in manuals:
        title = set(tokens(doc["title"] + " " + doc["section"]))
        content = set(tokens(doc["text"]))
        score = 3 * len(q & title) + len(q & content)
        if score > 0:
            results.append({"source_id": doc["id"], "title": doc["title"], "section": doc["section"], "excerpt": doc["text"][:330], "score": score})
    results.sort(key=lambda d: (-d["score"], d["source_id"]))
    return results[:k]


@dataclass(frozen=True)
class Triage:
    category: str
    confidence: float
    risk: str
    status: str
    citations: list[dict[str, Any]]
    rationale: str


def triage(text: str, manuals: list[dict[str, str]] | None = None) -> Triage:
    docs = manuals if manuals is not None else load_manuals()
    category, confidence, scores = classify(text)
    conflicting_domains = sum(value > 0 for value in scores.values()) > 1
    cites = retrieve(text, docs)
    t = set(tokens(text))
    high = category == "safety" or bool(t & DANGEROUS)
    uncertain = category == "unknown" or confidence < 0.65 or not cites or conflicting_domains
    risk = "high" if high else ("uncertain" if uncertain else "routine")
    status = "pending_review" if high or uncertain else "approved_for_mock_dispatch"
    if risk == "high":
        rationale = "Safety-sensitive request: mandatory qualified human review; no operational instructions or automatic dispatch."
    elif risk == "uncertain":
        rationale = "Low-confidence or unsupported request: human review required; no unsupported instructions."
    else:
        rationale = "Routine synthetic ticket: eligible only for local mock dispatch, subject to recorded audit."
    return Triage(category, confidence, risk, status, cites, rationale)


def baseline(text: str) -> str:
    """Baseline for evaluation: first keyword encountered in fixed category order."""
    t = tokens(text)
    for name in ("maintenance", "quality", "safety"):
        if any(word in RULES[name] for word in t):
            return name
    return "unknown"
