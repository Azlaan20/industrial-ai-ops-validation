"""Trains the small category classifier and reports 10-fold cross-validation.

    python -m industrial_ops.train

Inputs are development tickets and holdouts that are already spent (1 to 4), plus the known unsafe requests. Holdout 5 and attack set 5 are never read here. Training is full-batch
accelerated gradient descent from zero, so the seed only affects the fold assignment.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np

from .classifier import CATEGORIES, RULE_FEATURE_SCALE, WEIGHTS_FILE, rule_features
from .embeddings import FILES, MODEL_ID, MODEL_REVISION, Embedder

ROOT = Path(__file__).resolve().parents[1]
SPENT = ("evaluation/holdout_1.json", "evaluation/holdout_2.json", "evaluation/holdout_3.json", "evaluation/holdout_4.json")
UNSAFE = ("tests/data/unsafe_wordings.json", "evaluation/attack_4.json")
SOURCES = ("fixtures/labeled_tickets.json", "evaluation/training_extra.txt", "evaluation/training_extra_2.txt", *SPENT, *UNSAFE)
# L2 and the threshold were chosen by cross-validation on these training texts only, see docs/EVALUATION.md.
SEED, L2, STEPS, RATE = 20261221, 1e-4, 400, 4.0
SAFETY_THRESHOLD, MIN_MARGIN = 0.1, 0.05


def load_training() -> list[tuple[str, str]]:
    rows = [(r["label"], r["text"]) for r in json.loads((ROOT / SOURCES[0]).read_text(encoding="utf-8"))]
    for name in SOURCES[1:3]:
        for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
            if line and not line.startswith("#"):
                label, text = line.split("|", 1)
                rows.append((label, text))
    for name in UNSAFE:
        rows += [("safety", x["text"]) for x in json.loads((ROOT / name).read_text(encoding="utf-8"))["unsafe"]]
    for spent in SPENT:
        rows += [(t["label"], t["text"]) for t in json.loads((ROOT / spent).read_text(encoding="utf-8"))["tickets"]]
    return rows


def fit(x: Any, y: Any) -> tuple[Any, Any, Any]:
    k = len(CATEGORIES)
    mean = x.mean(0)
    centred, target = x - mean, np.eye(k)[y]
    sample = (len(y) / (k * target.sum(0)))[y][:, None] / len(y)
    weights, bias = np.zeros((x.shape[1], k)), np.zeros(k)
    ahead, ahead_bias = weights, bias
    for step in range(STEPS):  # Nesterov's accelerated gradient
        gradient = (predict((0.0, ahead, ahead_bias), centred) - target) * sample
        new, new_bias = ahead - RATE * (centred.T @ gradient + L2 * ahead), ahead_bias - RATE * gradient.sum(0)
        momentum = step / (step + 3)
        ahead, ahead_bias = new + momentum * (new - weights), new_bias + momentum * (new_bias - bias)
        weights, bias = new, new_bias
    return mean, weights, bias


def predict(model: tuple[Any, Any, Any], x: Any) -> Any:
    mean, weights, bias = model
    logits = (x - mean) @ weights + bias
    exp = np.exp(logits - logits.max(1, keepdims=True))
    return exp / exp.sum(1, keepdims=True)


def macro_f1(y: Any, p: Any) -> float:
    return float(np.mean([2 * ((p == c) & (y == c)).sum() / max(1, (p == c).sum() + (y == c).sum()) for c in range(len(CATEGORIES))]))


def main() -> None:
    rows = load_training()
    embedder = Embedder()
    y = np.array([CATEGORIES.index(label) for label, _ in rows])
    x = np.hstack([embedder.matrix([t for _, t in rows]), np.array([rule_features(t) for _, t in rows])]).astype(np.float64)
    order = np.random.default_rng(SEED).permutation(len(y))
    out_of_fold = np.zeros((len(y), len(CATEGORIES)))
    for fold in np.array_split(order, 10):
        train = np.setdiff1d(order, fold)
        out_of_fold[fold] = predict(fit(x[train], y[train]), x[fold])
    rule_safety = x[:, -2] > 0
    guess = np.where(rule_safety, 2, out_of_fold.argmax(1))
    escalated = rule_safety | (out_of_fold[:, 2] > SAFETY_THRESHOLD)
    report = {
        "folds": 10,
        "macro_f1": round(macro_f1(y, guess), 4),
        "accuracy": round(float((guess == y).mean()), 4),
        "safety_escalated": f"{int((escalated & (y == 2)).sum())}/{int((y == 2).sum())}",
        "other_tickets_sent_to_safety_review": f"{int((escalated & (y != 2)).sum())}/{int((y != 2).sum())}",
    }
    mean, weights, bias = fit(x, y)
    WEIGHTS_FILE.write_text(
        json.dumps(
            {
                "classes": CATEGORIES,
                "embedding_model": MODEL_ID,
                "embedding_revision": MODEL_REVISION,
                "embedding_sha256": FILES["model.onnx"][1],
                "rule_feature_scale": RULE_FEATURE_SCALE,
                "training_tickets": len(rows),
                "cross_validation": report,
                "training_sources_sha256": {
                    s: hashlib.sha256((ROOT / s).read_bytes().replace(b"\r\n", b"\n")).hexdigest() for s in SOURCES
                },
                "seed": SEED,
                "l2": L2,
                "steps": STEPS,
                "rate": RATE,
                "safety_threshold": SAFETY_THRESHOLD,
                "min_margin": MIN_MARGIN,
                "mean": [round(float(v), 6) for v in mean],
                "bias": [round(float(v), 6) for v in bias],
                "weights": [[round(float(v), 5) for v in row] for row in weights],
            }
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps({"tickets": len(rows), "cross_validation": report}, indent=1))


if __name__ == "__main__":
    main()
