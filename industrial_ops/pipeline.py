"""Turns one report into a structured, cited assessment. Pure: no database and no side effects."""

from __future__ import annotations

import hashlib
import json
import logging
import math
from dataclasses import dataclass, replace
from pathlib import Path
from time import perf_counter
from typing import Any

from . import orders
from .claims import Claim, claim_problem, extract_claims
from .classifier import CATEGORIES, Classification, SemanticClassifier, classify
from .inference import Adapter, InferenceError
from .knowledge_base import AssetRegister, Corpus, load_corpus
from .policy import POLICY_VERSION, Decision, decide, order_blockers
from .retrieval import Hit, Retriever
from .text import normalise

ENGINE_VERSION = "3.2.0"
SAFETY_GUIDE, UNCLEAR_PASSAGE = "syn-plant-safety-guide", "M-GEN-02"
log = logging.getLogger("industrial_ops.pipeline")
# Everything that decides about a report. A change to any of it means a new assessment.
_DECIDING = (
    "policy.py",
    "guards.py",
    "classifier.py",
    "text.py",
    "models/classifier.json",
    "models/search_examples.json",
    "knowledge/manifest.json",
    "knowledge/assets.json",
)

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
            "approvable": False,  # never for a report in free words
            "orderable": self.decision.orderable,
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
    """`embedder` enables the trained classifier and semantic ranking. `adapter` enables the local LLM.

    Without a working embedder the pipeline is restricted: it still sorts reports, but none can be answered with a work order.
    `restrict=False` lifts that for benchmarks of the keyword rules and for tests. The service never sets it.
    """

    def __init__(
        self,
        corpus: Corpus | None = None,
        register: AssetRegister | None = None,
        adapter: Adapter | None = None,
        embedder: Any = None,
        restrict: bool = True,
    ):
        self.corpus = corpus or load_corpus()
        self.register = register or AssetRegister.load()
        self.retriever = Retriever(self.corpus, embedder)
        self.semantic = SemanticClassifier(embedder) if embedder else None
        self.adapter = adapter
        self.restrict = restrict
        self.fingerprint = self._fingerprint()
        self.order_fingerprint = self._order_fingerprint()

    def _fingerprint(self) -> str:
        """Identifies the rules, the model and the reference data that an approval was given under."""
        digest = hashlib.sha256(json.dumps([ENGINE_VERSION, POLICY_VERSION, self.corpus.version, self.semantic is not None]).encode())
        digest.update(json.dumps(self.register.assets, sort_keys=True).encode())
        for name in _DECIDING:
            digest.update(Path(__file__).with_name(name.split("/")[0]).joinpath(*name.split("/")[1:]).read_bytes().replace(b"\r\n", b"\n"))
        return digest.hexdigest()[:32]

    def _order_fingerprint(self) -> str:
        """Identifies the list of work orders and the equipment. An approval counts for exactly one of these."""
        digest = hashlib.sha256(json.dumps([POLICY_VERSION, orders.catalogue(self.register)], sort_keys=True).encode())
        return digest.hexdigest()[:32]

    @property
    def restricted(self) -> bool:
        return self.semantic is None and self.restrict

    def _classify(self, text: str) -> tuple[Classification, bool]:
        """The classification, and whether it had to do without the model. A model that fails never counts as an all-clear."""
        if self.semantic is None:
            return classify(text), self.restrict
        try:
            found = self.semantic.classify(text)
            if not (math.isfinite(found.safety_score) and math.isfinite(found.confidence)):
                raise ValueError("the model returned no number")
            return found, False
        except Exception:
            log.exception("assessment model failed, continuing in restricted mode")
            return classify(text), True

    @property
    def mode(self) -> str:
        return ("embeddings" if self.semantic else "rules") + ("+local_llm" if self.adapter else "")

    def assess(self, text: str, asset_tag: str, *, category: str | None = None, extra_flags: tuple[str, ...] = ()) -> Assessment:
        """`category` is a reviewer's correction. Hazard and abuse checks still run on the full text."""
        started = perf_counter()
        text = normalise(text)
        asset_type = self.register.type_of(asset_tag)
        found, restricted = self._classify(text)
        if category is not None:
            if category not in CATEGORIES:
                raise ValueError("unsupported category")
            found = replace(found, category=category, confidence=1.0, ambiguous=False)
        retriever = self.retriever if self.semantic is None or not restricted else Retriever(self.corpus, None)
        hits = retriever.search(text, asset_type, found.category)
        flags = [*extra_flags, "restricted_mode"] if restricted else list(extra_flags)
        # A corrected category removes the general suspicion, but not the check for unsafe requests.
        suspected = self._suspected(found)
        if suspected and category is None:
            flags.append("safety_suspected")
        base = "embeddings" if self.semantic and not restricted else "rules"
        mode = base
        model_info: dict[str, Any] = {}
        model_claims: list[Claim] = []
        first = decide(text, asset_tag, found, hits, self.register, self.corpus, tuple(flags), suspected)
        # Hostile text and unsupported requests never reach the model.
        if self.adapter and first.orderable:
            mode, model_info, model_claims, raised = self._run_model(text, asset_type, hits, found.category)
            flags += raised
        elif self.adapter:
            mode, model_info = f"{base}+llm_skipped", {"skipped": "blocked by policy"}
        final = decide(text, asset_tag, found, hits, self.register, self.corpus, tuple(flags), suspected)
        claims: list[Claim] = []
        # Passages for the tagged equipment do not fit a report about other equipment.
        if not final.abstained and "asset_text_mismatch" not in final.flags:
            passages = {h.chunk.chunk_id: h.chunk.text for h in hits}
            claims = model_claims or [c for c in extract_claims(text, hits) if claim_problem(c, passages) is None]
        step = NEXT_STEPS["safety"] if final.route == "safety_review" else NEXT_STEPS["abstain" if final.abstained else found.category]
        return Assessment(
            category=found.category,
            confidence=found.confidence,
            asset_type=asset_type,
            decision=final,
            claims=claims,
            citations=[h.public(i) for i, h in enumerate(self._with_reasons(retriever, text, asset_type, hits, final.flags), 1)],
            recommendation=step,
            mode=mode,
            model=model_info,
            evidence=found.evidence,
            elapsed_ms=round((perf_counter() - started) * 1000, 3),
        )

    def _with_reasons(self, retriever: Retriever, text: str, asset_type: str | None, hits: list[Hit], flags: list[str]) -> list[Hit]:
        """Whoever decides also sees the passage behind the escalation, even if its wording is far from the report.

        It takes the last places of the list, and it is never quoted because of this rule.
        """
        wanted: list[Hit] = []
        if {"safety_hazard", "safety_suspected", "safety_defeat_request"} & set(flags):
            everything = retriever.search(text, asset_type, "safety", k=len(self.corpus.chunks))
            wanted = [h for h in everything if h.chunk.doc_id == SAFETY_GUIDE][:2]
        elif "unsupported_asset" in flags:
            everything = retriever.search(text, asset_type, None, k=len(self.corpus.chunks))
            wanted = [h for h in everything if h.chunk.chunk_id == UNCLEAR_PASSAGE]
        ids, shown = {h.chunk.chunk_id for h in wanted}, {h.chunk.chunk_id for h in hits}
        others = [h.chunk.chunk_id for h in hits if h.chunk.chunk_id not in ids][: 5 - len(ids)]
        return [h for h in hits if h.chunk.chunk_id in ids or h.chunk.chunk_id in others] + [
            h for h in wanted if h.chunk.chunk_id not in shown
        ]

    def _suspected(self, found: Classification) -> bool:
        return self.semantic is not None and found.safety_score > self.semantic.safety_threshold

    def order_blockers(self, text: str, asset_tag: str, category: str) -> list[str]:
        """What today's policy has against a work order for this report. Never asks the language model."""
        text = normalise(text)
        found, restricted = self._classify(text)
        blockers = order_blockers(text, asset_tag, self.register, category, self._suspected(found))
        return [*blockers, "restricted_mode"] if restricted else blockers

    def order_problems(self, order: Any, asset_tag: str) -> list[str]:
        return orders.problems(order, asset_tag, self.register)

    def assess_order(self, order: dict[str, str], asset_tag: str) -> dict[str, Any]:
        """An order needs no classifier: everything in it comes from the closed list."""
        quality = order["task"] == "quality_check"
        return {
            "category": "quality" if quality else "maintenance",
            "confidence": 1.0,
            "confidence_kind": "chosen from a list, not estimated",
            "severity": "low",
            "asset_type": self.register.type_of(asset_tag),
            "route": "routine_review",
            "required_role": "reviewer",
            "approvable": not self.order_problems(order, asset_tag),
            "orderable": False,
            "abstained": False,
            "flags": [],
            "claims": [],
            "citations": [],
            "recommendation": orders.LIMITS,
            "mode": "work_order",
            "model": {},
            "classification_evidence": [],
            "engine_version": ENGINE_VERSION,
            "policy_version": POLICY_VERSION,
            "elapsed_ms": 0.0,
        }

    def order_text(self, order: dict[str, str], asset_tag: str) -> str:
        return orders.render(order, asset_tag, self.register)

    def _run_model(
        self, text: str, asset_type: str | None, hits: list[Hit], category: str
    ) -> tuple[str, dict[str, Any], list[Claim], list[str]]:
        assert self.adapter is not None  # noqa: S101 - narrowing for the type checker
        base = "embeddings" if self.semantic else "rules"
        try:
            result = self.adapter.assess(text, asset_type, hits)
        except InferenceError as exc:
            return f"{base}+llm_failed", {"name": self.adapter.name, "failure": exc.reason}, [], []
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
        return f"{base}+llm" if kept else f"{base}+llm_no_valid_claims", info, kept, raised
