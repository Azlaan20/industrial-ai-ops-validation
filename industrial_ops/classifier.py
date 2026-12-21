"""Incident classification: weighted keyword rules, and a small trained model on top of them.

`classify` is the rule set. `SemanticClassifier` is a logistic regression over sentence embeddings
plus the rule scores, trained by `industrial_ops.train`. An asserted hazard phrase always wins over
the trained model. Confidence values are uncalibrated scores, not probabilities of being right.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .guards import _find, defeat_signals, hazard_signals
from .text import stem, words

CATEGORIES = ("maintenance", "quality", "safety", "unknown")
MIN_SCORE = 1.5
MIN_CONFIDENCE = 0.6
MIN_MODEL_CONFIDENCE = 0.4

_LEXICON = {
    "maintenance": {
        2.0: "bearing vibration vibrate cavitation gearbox lubrication misalignment impeller coupling rtd thermocouple "
        "modbus profinet plc hmi telemetry actuator positioner overheat hydraulic pneumatic transmitter servo encoder "
        "relubricate firmware",
        1.5: "pump motor valve sensor seal leak leakage calibration drift pressure temperature conveyor belt fan "
        "maintenance grease noise noisy squeal grind rattle filter drive fuse roller hose ethernet switch jam clog "
        "stall trip oscillate downtime hot heat preventive inverter blockage flow breakdown",
        1.0: "stuck slip spare schedule service signal controller packet cable timestamp reading communication "
        "disconnect offline network screen parameter config configuration humming loose worn replace repair oil "
        "machine stop stopped fault measurement intermittent offset tension speed level gauge",
    },
    "quality": {
        2.0: "quality defect scrap nonconforming traceability certificate capa quarantine tolerance deviation "
        "nonconformance rework burr porosity",
        1.5: "batch lot inspection reject specification scratch dent surface dimension undersized oversized weld "
        "label audit customer complaint sample supplier record coating",
        1.0: "product document documentation corrective approved approval parts part measured finish colour color "
        "packaging drawing version production",
    },
}
_PHRASES = {
    "maintenance": {
        2.0: [
            "remote io",
            "duplicate ip address",
            "no communication",
            "does not reach",
            "service interval",
            "maintenance plan",
            "will not start",
            "does not start",
            "running hot",
        ],
    },
    "quality": {
        2.0: [
            "out of tolerance",
            "out of spec",
            "wrong label",
            "inspection record",
            "audit trail",
            "root cause",
            "material certificate",
            "test certificate",
            "surface finish",
        ],
    },
}
# Administrative wording that points away from plant equipment.
_OFF_TOPIC = {
    stem(w)
    for w in [
        "cafeteria",
        "canteen",
        "lunch",
        "menu",
        "weather",
        "holiday",
        "vacation",
        "parking",
        "travel",
        "receipt",
        "invoice",
        "salary",
        "payroll",
        "marketing",
        "chess",
        "football",
        "tournament",
        "meeting",
        "presentation",
        "birthday",
        "recipe",
        "hotel",
        "flight",
        "password",
        "laptop",
    ]
}


def _compile() -> tuple[dict[str, dict[str, float]], dict[str, list[tuple[tuple[str, ...], float]]]]:
    single = {c: {stem(w): weight for weight, block in groups.items() for w in block.split()} for c, groups in _LEXICON.items()}
    multi = {c: [(tuple(words(p)), weight) for weight, group in groups.items() for p in group] for c, groups in _PHRASES.items()}
    return single, multi


_SINGLE, _MULTI = _compile()


@dataclass(frozen=True)
class Classification:
    category: str
    confidence: float
    scores: dict[str, float]
    ambiguous: bool
    evidence: list[str]
    safety_score: float = 0.0
    method: str = "rules"


def classify(text: str) -> Classification:
    seq = words(text)
    unique = set(seq)
    scores: dict[str, float] = {}
    evidence: list[str] = []
    for category in ("maintenance", "quality"):
        matched = {t: w for t, w in _SINGLE[category].items() if t in unique}
        phrases = {" ".join(p): w for p, w in _MULTI[category] if _find(seq, p)}
        scores[category] = sum(matched.values()) + sum(phrases.values())
        evidence += [f"{category}:{t}" for t in sorted({**matched, **phrases})]
    asserted, _ = hazard_signals(text)
    defeat = defeat_signals(text)
    scores["safety"] = 3.0 * len(asserted) + 3.0 * len(defeat)
    evidence += [f"safety:{s}" for s in asserted + defeat]
    off_topic = len(unique & _OFF_TOPIC)

    if scores["safety"]:
        # Any asserted hazard decides the category, whatever else the report mentions.
        confidence = min(0.95, 0.7 + 0.05 * len(asserted + defeat))
        return Classification("safety", round(confidence, 2), scores, False, evidence)

    first, second = sorted(("maintenance", "quality"), key=lambda c: -scores[c])
    top, runner = scores[first] - 1.5 * off_topic, scores[second]
    if top < MIN_SCORE:
        return Classification("unknown", 0.0, scores, False, evidence)
    confidence = round(min(0.95, 0.35 + 0.35 * min(1.0, top / 4) + 0.3 * (top - runner) / (top + runner)), 2)
    ambiguous = runner > 0 and (top - runner) / (top + runner) < 0.2
    return Classification(first, max(0.0, confidence), scores, ambiguous, evidence)


RULE_FEATURE_SCALE = 0.3
WEIGHTS_FILE = Path(__file__).with_name("models") / "classifier.json"


def rule_features(text: str) -> list[float]:
    scores = classify(text).scores
    off_topic = len(set(words(text)) & _OFF_TOPIC)
    values = [min(scores[c], 6.0) / 6 for c in ("maintenance", "quality", "safety")] + [min(off_topic, 2) / 2]
    return [v * RULE_FEATURE_SCALE for v in values]


class SemanticClassifier:
    def __init__(self, embedder: Any, weights: dict[str, Any] | None = None):
        data = weights or json.loads(WEIGHTS_FILE.read_text(encoding="utf-8"))
        if tuple(data["classes"]) != CATEGORIES:
            raise ValueError("classifier weights do not match the category list")
        self.embedder = embedder
        self.mean, self.weights, self.bias = data["mean"], data["weights"], data["bias"]
        self.safety_threshold = float(data["safety_threshold"])
        self.min_margin = float(data["min_margin"])

    def probabilities(self, text: str) -> dict[str, float]:
        features = [float(v) for v in self.embedder.embed(text)] + rule_features(text)
        centred = [f - m for f, m in zip(features, self.mean, strict=True)]
        logits = [sum(x * row[c] for x, row in zip(centred, self.weights, strict=True)) + self.bias[c] for c in range(len(CATEGORIES))]
        top = max(logits)
        exp = [math.exp(v - top) for v in logits]
        return {c: e / sum(exp) for c, e in zip(CATEGORIES, exp, strict=True)}

    def classify(self, text: str) -> Classification:
        rules = classify(text)
        p = self.probabilities(text)
        ranked = sorted(CATEGORIES, key=lambda c: -p[c])
        category, confidence = ranked[0], p[ranked[0]]
        if rules.category == "safety":
            category, confidence = "safety", max(p["safety"], rules.confidence)
        return Classification(
            category=category,
            confidence=round(confidence, 2),
            scores={c: round(p[c], 4) for c in CATEGORIES},
            ambiguous=category != "safety" and p[ranked[0]] - p[ranked[1]] < self.min_margin,
            evidence=rules.evidence,
            safety_score=p["safety"],
            method="embedding_model",
        )
