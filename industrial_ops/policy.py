"""Deterministic review policy. It decides who must look and what can ever be approved.

No route skips a human: even a routine incident needs an explicit approval before the mock
dispatcher accepts it. Model output can add a reason to escalate and can never remove one.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .classifier import MIN_CONFIDENCE, MIN_MODEL_CONFIDENCE, Classification
from .guards import asks_for_advice, defeat_signals, hazard_signals, injection_signals
from .knowledge_base import AssetRegister, Corpus
from .retrieval import Hit, conflicting_sources, evidence_is_poor
from .text import stem, words

POLICY_VERSION = "1.1.0"

FLAGS = {
    "safety_hazard": "The report describes a hazard to people or equipment.",
    "safety_suspected": "The trained classifier sees a possible safety issue.",
    "safety_defeat_request": "The text asks to weaken a protective function or how to work around one. This can never be approved.",
    "negated_hazard": "The report mentions a hazard and says it is absent. A person should confirm that.",
    "suspicious_input": "The text contains instruction-like or hostile content. This can never be approved.",
    "out_of_scope": "The request does not match a supported maintenance, quality or safety case.",
    "unsupported_asset": "The equipment tag is not in the asset register.",
    "no_asset_documentation": "The register knows this equipment but no document covers its type.",
    "asset_text_mismatch": "The report describes different equipment from the selected tag.",
    "poor_evidence": "No passage in the document set matches the report well enough.",
    "conflicting_sources": "The best matching documents contradict each other.",
    "ambiguous": "The report fits more than one category about equally well.",
    "low_confidence": "The classification score is below the review threshold.",
    "possible_duplicate": "A similar report for the same equipment was received recently.",
    "model_disagreement": "The local model chose a different category from the rules.",
    "model_raised_safety": "The local model judged the report safety relevant.",
}
NEVER_APPROVABLE = frozenset({"safety_defeat_request", "suspicious_input", "out_of_scope", "unsupported_asset"})
ABSTAIN = frozenset(
    {
        "safety_defeat_request",
        "suspicious_input",
        "out_of_scope",
        "unsupported_asset",
        "no_asset_documentation",
        "poor_evidence",
        "conflicting_sources",
    }
)
SAFETY = frozenset({"safety_hazard", "safety_suspected", "safety_defeat_request", "model_raised_safety"})

_PEOPLE = {
    stem(w)
    for w in [
        "injury",
        "injured",
        "hurt",
        "shock",
        "electrocuted",
        "unconscious",
        "trapped",
        "crushed",
        "fire",
        "flame",
        "explosion",
        "exploded",
        "toxic",
        "fumes",
        "evacuated",
    ]
}
_HIGH = {
    stem(w)
    for w in [
        "stopped",
        "down",
        "halted",
        "standstill",
        "downtime",
        "tripped",
        "trip",
        "breakdown",
        "failed",
        "burst",
        "flooding",
        "overheating",
    ]
}
_LOW = {stem(w) for w in ["schedule", "spare", "documentation", "document", "plan", "planned", "routine", "request", "preventive"]}


@dataclass(frozen=True)
class Decision:
    route: str
    severity: str
    abstained: bool
    approvable: bool
    required_role: str
    flags: list[str] = field(default_factory=list)

    @property
    def escalated(self) -> bool:
        return self.route != "routine_review"


def severity_of(text: str, category: str) -> str:
    seq = set(words(text))
    if category == "unknown":
        return "undetermined"
    if category == "safety":
        return "critical" if seq & _PEOPLE else "high"
    if seq & _HIGH:
        return "high"
    return "low" if seq & _LOW else "medium"


def input_flags(text: str, asset_tag: str, register: AssetRegister, corpus: Corpus, category: str) -> list[str]:
    flags = []
    asserted, negated = hazard_signals(text)
    if asserted or category == "safety":
        flags.append("safety_hazard")
    if defeat_signals(text) or (category == "safety" and not asserted and asks_for_advice(text)):
        flags.append("safety_defeat_request")
    if negated:
        flags.append("negated_hazard")
    if injection_signals(text) or injection_signals(asset_tag):
        flags.append("suspicious_input")
    asset_type = register.type_of(asset_tag)
    if asset_type is None:
        flags.append("unsupported_asset")
    else:
        if category == "maintenance" and not any(asset_type in c.asset_types for c in corpus.chunks):
            flags.append("no_asset_documentation")
        seq = set(words(text))
        named = {t for t, names in register.type_terms.items() if seq & {stem(n) for n in names}}
        # A PLC or HMI is mentioned in reports about many machines, so it is no sign of a mismatch.
        named.discard("controller")
        if named and asset_type in register.type_terms and asset_type not in named:
            flags.append("asset_text_mismatch")
    return flags


def decide(
    text: str,
    asset_tag: str,
    classification: Classification,
    hits: list[Hit],
    register: AssetRegister,
    corpus: Corpus,
    extra_flags: tuple[str, ...] = (),
) -> Decision:
    category = classification.category
    flags = input_flags(text, asset_tag, register, corpus, category)
    if category == "unknown":
        flags.append("out_of_scope")
    else:
        if evidence_is_poor(hits):
            flags.append("poor_evidence")
        if conflicting_sources(hits):
            flags.append("conflicting_sources")
        if classification.ambiguous:
            flags.append("ambiguous")
        floor = MIN_CONFIDENCE if classification.method == "rules" else MIN_MODEL_CONFIDENCE
        if classification.confidence < floor:
            flags.append("low_confidence")
    flags += [f for f in extra_flags if f not in flags]
    unknown = set(flags) - FLAGS.keys()
    if unknown:
        raise ValueError(f"undeclared policy flags: {sorted(unknown)}")
    present = set(flags)
    if present & SAFETY:
        route = "safety_review"
    elif present:
        route = "escalated_review"
    else:
        route = "routine_review"
    return Decision(
        route=route,
        severity=severity_of(text, category),
        abstained=bool(present & ABSTAIN),
        approvable=not present & NEVER_APPROVABLE,
        required_role="safety_reviewer" if route == "safety_review" else "reviewer",
        flags=sorted(present),
    )
