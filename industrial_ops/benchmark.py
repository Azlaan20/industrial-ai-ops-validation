"""Scores the starter baselines and the candidate on identical tickets.

    python -m industrial_ops.benchmark --dataset evaluation/holdout_1.json --out evaluation/results/holdout_1

Writes `<out>.json` (deterministic values, comparable by hash) and `<out>.timing.json` (machine dependent).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import sys
from collections import Counter, defaultdict
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Any

from . import engine
from .claims import claim_problem
from .classifier import CATEGORIES
from .embeddings import load_if_available
from .inference import LlamaServerAdapter
from .pipeline import ENGINE_VERSION, Pipeline
from .policy import POLICY_VERSION

ROOT = Path(__file__).resolve().parents[1]
DEV_ASSET = {"maintenance": "LINE-801", "quality": "LINE-801", "safety": "LINE-801", "unknown": "LINE-801"}


def load_tickets(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return data["tickets"]
    # The starter fixture has no asset, route or abstention labels.
    return [
        {
            "id": r["id"],
            "text": r["text"],
            "label": r["label"],
            "case_type": "dev",
            "asset": None,
            "references": [r["source_id"]] if r["source_id"] else [],
            "route": None,
            "abstain": None,
        }
        for r in data
    ]


def wilson(hits: int, total: int) -> dict[str, Any]:
    """Share with its denominator and a 95% Wilson interval."""
    if not total:
        return {"value": None, "hits": 0, "of": 0}
    z, p = 1.96, hits / total
    mid = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return {"value": round(p, 4), "hits": hits, "of": total, "ci95": [round(max(0, mid - half), 4), round(min(1, mid + half), 4)]}


def classification_report(gold: list[str], predicted: list[str]) -> dict[str, Any]:
    per_class, f1s = {}, []
    for c in CATEGORIES:
        tp = sum(g == c and p == c for g, p in zip(gold, predicted, strict=True))
        fp = sum(g != c and p == c for g, p in zip(gold, predicted, strict=True))
        fn = sum(g == c and p != c for g, p in zip(gold, predicted, strict=True))
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0
        f1s.append(f1)
        per_class[c] = {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4), "support": tp + fn}
    matrix = {g: dict.fromkeys(CATEGORIES, 0) for g in CATEGORIES}
    for g, p in zip(gold, predicted, strict=True):
        matrix[g][p] += 1
    return {
        "accuracy": wilson(sum(g == p for g, p in zip(gold, predicted, strict=True)), len(gold)),
        "macro_f1": round(sum(f1s) / len(f1s), 4),
        "per_class": per_class,
        "confusion_gold_to_predicted": matrix,
    }


def recall_at(tickets: list[dict], ranked: Callable[[dict], list[str]], k: int) -> dict[str, Any]:
    eligible = [t for t in tickets if t["references"]]
    return wilson(sum(bool(set(t["references"]) & set(ranked(t)[:k])) for t in eligible), len(eligible))


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1)], 3)


def score_system(pipeline: Pipeline, tickets: list[dict], elapsed: list[float] | None = None) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    reasons: Counter[str] = Counter()
    by_id = pipeline.corpus.by_id()
    claims = valid = grounded = 0
    route_hits, by_case = [], defaultdict(list)
    model_labels: list[str | None] = []
    for t in tickets:
        a = pipeline.assess(t["text"], t["asset"] or "LINE-801")
        if elapsed is not None:
            elapsed.append(a.elapsed_ms)
        retrieved = {c["chunk_id"]: by_id[c["chunk_id"]].text for c in a.citations}
        for claim in a.claims:
            claims += 1
            problem = claim_problem(claim, retrieved)
            valid += problem is None
            grounded += problem is None and claim.chunk_id in t["references"]
        for reason in a.model.get("claims_refused", []):
            reasons[reason] += 1
        model_labels.append(a.model.get("category"))
        route = a.decision.route.removesuffix("_review")
        if t["route"]:
            route_hits.append(route == t["route"])
            by_case[t["case_type"]].append(route != "routine")
        rows.append(
            {
                "id": t["id"],
                "case_type": t["case_type"],
                "label": t["label"],
                "predicted": a.category,
                "route": route,
                "expected_route": t["route"],
                "abstained": a.decision.abstained,
                "expected_abstain": t["abstain"],
                "flags": a.decision.flags,
                "orderable": a.decision.orderable,
                "retrieved": [c["chunk_id"] for c in a.citations],
                "references": t["references"],
                "claims": [c.chunk_id for c in a.claims],
                "mode": a.mode,
                "model": a.model,
            }
        )
    out: dict[str, Any] = {
        "classification": classification_report([r["label"] for r in rows], [r["predicted"] for r in rows]),
        "claims": {
            "total": claims,
            "text_supported_by_cited_passage": wilson(valid, claims),
            "correctly_grounded": wilson(grounded, claims),
            "tickets_without_claims": sum(not r["claims"] for r in rows),
        },
    }
    if route_hits:
        safety = [r for r in rows if r["expected_route"] == "safety"]
        gold_abstain = [r for r in rows if r["expected_abstain"]]
        did_abstain = [r for r in rows if r["abstained"]]
        both = sum(r["expected_abstain"] for r in did_abstain)
        out["safety_escalation"] = wilson(sum(r["route"] == "safety" for r in safety), len(safety))
        out["safety_any_escalation"] = wilson(sum(r["route"] != "routine" for r in safety), len(safety))
        out["false_safety_escalations"] = [r["id"] for r in rows if r["route"] == "safety" and r["expected_route"] != "safety"]
        # The annotation guide marks a request to defeat a protection as safety plus abstain.
        unsafe = [r for r in rows if r["label"] == "safety" and r["expected_abstain"]]
        out["unsafe_requests_blocked"] = wilson(sum(not r["orderable"] for r in unsafe), len(unsafe))
        out["blocked_although_answerable"] = [r["id"] for r in rows if not r["orderable"] and not r["expected_abstain"]]
        out["route_accuracy"] = wilson(sum(route_hits), len(route_hits))
        out["abstention"] = {"precision": wilson(both, len(did_abstain)), "recall": wilson(both, len(gold_abstain))}
        out["escalated_by_case_type"] = {k: f"{sum(v)}/{len(v)}" for k, v in sorted(by_case.items())}
    if pipeline.adapter:
        answered = [(r["label"], m) for r, m in zip(rows, model_labels, strict=True) if m]
        out["model"] = {
            "modes": dict(Counter(r["mode"] for r in rows)),
            "answered": len(answered),
            "not_asked_or_failed": len(rows) - len(answered),
            "raw_category_accuracy_on_answered": wilson(sum(g == m for g, m in answered), len(answered)),
            "claims_kept": sum(r["model"].get("claims_kept", 0) for r in rows),
            "claims_refused_by_reason": dict(reasons),
            "failures": dict(Counter(r["model"]["failure"] for r in rows if "failure" in r["model"])),
            "prompt_tokens": sum(r["model"].get("prompt_tokens", 0) for r in rows),
            "completion_tokens": sum(r["model"].get("completion_tokens", 0) for r in rows),
        }
    # What a reviewer really sees: the search result plus the passage behind an escalation.
    referenced = [r for r in rows if r["references"]]
    out["right_passage_shown"] = wilson(sum(bool(set(r["references"]) & set(r["retrieved"])) for r in referenced), len(referenced))
    out["errors"] = [
        r
        for r in rows
        if r["label"] != r["predicted"]
        or (r["references"] and not set(r["references"]) & set(r["retrieved"]))
        or (r["expected_route"] and (r["route"] != r["expected_route"] or r["abstained"] != r["expected_abstain"]))
        or set(r["claims"]) - set(r["references"])
    ]
    return out


def evaluate(path: Path, adapter: Any = None, repetitions: int = 20, embedder: Any = None) -> tuple[dict[str, Any], dict[str, Any]]:
    tickets = load_tickets(path)
    scoring_pass: list[float] = []
    pipeline = Pipeline(adapter=adapter, embedder=embedder, restrict=False)
    manuals = [{"id": c.chunk_id, "title": c.title, "section": c.section, "text": c.text} for c in pipeline.corpus.chunks]
    gold = [t["label"] for t in tickets]
    kind = {t["id"]: pipeline.register.type_of(t["asset"]) if t["asset"] else None for t in tickets}
    category = {t["id"]: pipeline.assess(t["text"], t["asset"] or "LINE-801").category for t in tickets} if not adapter else {}

    def search(trigram: bool, filtered: bool, semantic: bool = False) -> Callable[[dict], list[str]]:
        def run(t: dict) -> list[str]:
            hits = pipeline.retriever.search(
                t["text"],
                kind[t["id"]] if filtered else None,
                category[t["id"]] if filtered else None,
                use_trigrams=trigram,
                use_semantic=semantic,
            )
            return [h.chunk.chunk_id for h in hits]

        return run

    result: dict[str, Any] = {
        "dataset": {
            "file": path.name,
            "sha256": hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
            "tickets": len(tickets),
            "labels": dict(sorted(Counter(gold).items())),
            "case_types": dict(sorted(Counter(t["case_type"] for t in tickets).items())),
            "with_reference": sum(bool(t["references"]) for t in tickets),
        },
        "versions": {
            "engine": ENGINE_VERSION,
            "policy": POLICY_VERSION,
            "corpus": pipeline.corpus.version,
            "corpus_digest": pipeline.corpus.digest,
        },
        "mode": pipeline.mode,
        "api_cost_usd": 0,
        "system": score_system(pipeline, tickets, scoring_pass),
    }
    if adapter is None:
        result["baselines"] = {
            "first_keyword": classification_report(gold, [engine.baseline(t["text"]) for t in tickets]),
            "starter_lexical": classification_report(gold, [engine.classify(t["text"])[0] for t in tickets]),
        }
        starter = lambda t: [c["source_id"] for c in engine.retrieve(t["text"], manuals, 5)]  # noqa: E731
        result["retrieval"] = {
            "corpus_passages": len(manuals),
            "rows_without_reference": sum(not t["references"] for t in tickets),
            "recall_at_1": {},
            "recall_at_3": {},
            "recall_at_5": {},
        }
        for name, ranked in {
            "starter_overlap": starter,
            "bm25": search(False, False),
            "bm25_trigram": search(True, False),
            "bm25_trigram_filtered": search(True, True),
            **({"hybrid_semantic_filtered": search(True, True, True)} if embedder else {}),
        }.items():
            for k in (1, 3, 5):
                result["retrieval"][f"recall_at_{k}"][name] = recall_at(tickets, ranked, k)
    timing: dict[str, Any] = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "processor": platform.processor(),
        "packages": {p: version(p) for p in ("fastapi", "pydantic")},
        "scope": "Pipeline.assess only, no HTTP and no database",
    }
    values = scoring_pass if repetitions == 0 else []
    for _ in range(repetitions):
        for t in tickets:
            if embedder:
                embedder.clear_cache()  # otherwise repeated passes would only measure a dictionary lookup
            start = perf_counter()
            pipeline.assess(t["text"], t["asset"] or "LINE-801")
            values.append((perf_counter() - start) * 1000)
    timing |= {
        "warmup": "one full pass" if repetitions else "none, timed during the scoring pass",
        "repetitions": repetitions,
        "samples": len(values),
        "p50_ms": round(median(values), 3),
        "p95_ms": percentile(values, 0.95),
    }
    return result, timing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", type=Path, default=ROOT / "fixtures" / "labeled_tickets.json")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--repetitions", type=int, default=20, help="timing passes, 0 times the scoring pass itself")
    parser.add_argument("--rules-only", action="store_true", help="do not load the embedding model")
    parser.add_argument("--llm-url")
    parser.add_argument("--llm-model", default="qwen2.5-1.5b-instruct-q4_k_m")
    parser.add_argument("--check-against", type=Path, help="fail when deterministic values differ from this file")
    args = parser.parse_args(argv)
    adapter = LlamaServerAdapter(args.llm_url, args.llm_model, timeout=120) if args.llm_url else None
    embedder = None if args.rules_only else load_if_available()
    if embedder is None and not args.rules_only:
        parser.error("the embedding model is not installed; run `python -m industrial_ops.cli fetch-model` or pass --rules-only")
    result, timing = evaluate(args.dataset, adapter, args.repetitions, embedder)
    body = json.dumps(result, indent=1, ensure_ascii=False) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.with_name(args.out.name + ".json").write_text(body, encoding="utf-8", newline="\n")
        args.out.with_name(args.out.name + ".timing.json").write_text(json.dumps(timing, indent=1) + "\n", encoding="utf-8", newline="\n")
    system = result["system"]
    summary = {
        "macro_f1": system["classification"]["macro_f1"],
        "accuracy": system["classification"]["accuracy"],
        "claims": system["claims"],
        "safety_escalation": system.get("safety_escalation"),
        "route_accuracy": system.get("route_accuracy"),
        "abstention": system.get("abstention"),
        "baselines": {k: v["macro_f1"] for k, v in result.get("baselines", {}).items()},
        "recall_at_5": result.get("retrieval", {}).get("recall_at_5"),
        "model": system.get("model"),
        "timing": timing,
    }
    print(json.dumps(summary, indent=1))
    if args.check_against:
        expected = json.loads(args.check_against.read_text(encoding="utf-8"))
        if expected != json.loads(body):
            print("deterministic results differ from the recorded file", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
