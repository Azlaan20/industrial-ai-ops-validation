"""Turns one report into a structured, cited assessment. Pure: no database and no side effects."""

from __future__ import annotations

from dataclasses import dataclass, replace
from time import perf_counter
from typing import Any

from .classifier import CATEGORIES, Classification, classify
from .claims import Claim, claim_problem, extract_claims
from .inference import Adapter, InferenceError
from .knowledge_base import AssetRegister, Corpus, load_corpus
from .policy import POLICY_VERSION, Decision, decide
from .retrieval import Retriever
from .text import normalise

ENGINE_VERSION = "2.0.0"

NEXT_STEPS = {
    "safety": "Keep clear and follow the site emergency and safety procedure. A safety reviewer decides what happens next.",
    "maintenance": "Request a qualified maintenance inspection and record the observations named in the cited passages.",
    "quality": "Hold the affected material or record and request a quality assurance decision.",
    "abstain": "No technical recommendation. A reviewer needs to clarify the report or find valid documentation first.",
}


@dataclass(frozen=True)
class Assessment:
    category: str
    confidence: float
    asset_type: str | None
    decision: Decision
    claims: list[Claim]
    citations: list[dict[str, Any]]
    recommendation: str
    mode: str
    model: dict[str, Any]
    evidence: list[str]
    elapsed_ms: float

    def public(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "confidence": self.confidence,
            "confidence_kind": "heuristic score, not a probability",
            "severity": self.decision.severity,
            "asset_type": self.asset_type,
            "route": self.decision.route,
            "required_role": self.decision.required_role,
            "approvable": self.decision.approvable,
            "abstained": self.decision.abstained,
            "flags": self.decision.flags,
            "claims": [c.public() for c in self.claims],
            "citations": self.citations,
            "recommendation": self.recommendation,
            "mode": self.mode,
            "model": self.model,
            "classification_evidence": self.evidence,
            "engine_version": ENGINE_VERSION,
            "policy_version": POLICY_VERSION,
            "elapsed_ms": self.elapsed_ms,
        }


class Pipeline:
    def __init__(self, corpus: Corpus | None = None, register: AssetRegister | None = None, adapter: Adapter | None = None):
        self.corpus = corpus or load_corpus()
        self.register = register or AssetRegister.load()
        self.retriever = Retriever(self.corpus)
        self.adapter = adapter

    @property
    def mode(self) -> str:
        return "local_model" if self.adapter else "deterministic"

    def assess(self, text: str, asset_tag: str, *, category: str | None = None, extra_flags: tuple[str, ...] = ()) -> Assessment:
        """`category` is a reviewer's correction. Hazard and abuse checks still run on the full text."""
        started = perf_counter()
        text = normalise(text)
        asset_type = self.register.type_of(asset_tag)
        found: Classification = classify(text)
        if category is not None:
            if category not in CATEGORIES:
                raise ValueError("unsupported category")
            found = replace(found, category=category, confidence=1.0, ambiguous=False)
        hits = self.retriever.search(text, asset_type, found.category)
        flags = list(extra_flags)
        mode, model_info, model_claims = "deterministic", {}, []
        first = decide(text, asset_tag, found, hits, self.register, self.corpus, tuple(flags))
        # Hostile text and unsupported requests never reach the model.
        if self.adapter and first.approvable:
            mode, model_info, model_claims, raised = self._run_model(text, asset_type, hits, found.category)
            flags += raised
        elif self.adapter:
            mode, model_info = "deterministic_model_skipped", {"skipped": "blocked by policy"}
        final = decide(text, asset_tag, found, hits, self.register, self.corpus, tuple(flags))
        claims: list[Claim] = []
        if not final.abstained:
            passages = {h.chunk.chunk_id: h.chunk.text for h in hits}
            claims = model_claims or [c for c in extract_claims(text, hits) if claim_problem(c, passages) is None]
        step = NEXT_STEPS["safety"] if final.route == "safety_review" else NEXT_STEPS["abstain" if final.abstained else found.category]
        return Assessment(
            category=found.category,
            confidence=found.confidence,
            asset_type=asset_type,
            decision=final,
            claims=claims,
            citations=[h.public(i) for i, h in enumerate(hits, 1)],
            recommendation=step,
            mode=mode,
            model=model_info,
            evidence=found.evidence,
            elapsed_ms=round((perf_counter() - started) * 1000, 3),
        )

    def _run_model(self, text: str, asset_type: str | None, hits: list, category: str) -> tuple[str, dict[str, Any], list[Claim], list[str]]:
        assert self.adapter is not None
        try:
            result = self.adapter.assess(text, asset_type, hits)
        except InferenceError as exc:
            return "deterministic_fallback", {"name": self.adapter.name, "failure": exc.reason}, [], []
        # Only passages that were actually shown to the model can be cited.
        shown = {h.chunk.chunk_id: h.chunk.text for h in hits[:3]}
        kept, refused = [], []
        for item in result.output.claims:
            claim = Claim(item.text, item.chunk_id, item.quote)
            problem = claim_problem(claim, shown)
            if problem:
                refused.append(problem)
            elif claim not in kept:
                kept.append(claim)
        raised = []
        if result.output.category != category:
            raised.append("model_disagreement")
            if result.output.category == "safety":
                raised.append("model_raised_safety")
        info = {
            "name": result.model,
            "category": result.output.category,
            "enough_evidence": result.output.enough_evidence,
            "claims_kept": len(kept),
            "claims_refused": refused,
            "prompt_tokens": result.prompt_tokens,
            "completion_tokens": result.completion_tokens,
        }
        return "local_model" if kept else "local_model_rules_text", info, kept, raised
