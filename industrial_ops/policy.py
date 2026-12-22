"""Deterministic review policy. It decides who must look and what can ever be approved.

No route skips a human: even a routine incident needs an explicit approval before the mock
dispatcher accepts it. Model output can add a reason to escalate and can never remove one.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .classifier import MIN_CONFIDENCE, MIN_MODEL_CONFIDENCE, Classification
from .guards import asks_for_advice, defeat_signals, hazard_signals, injection_signals, names_protection
from .knowledge_base import AssetRegister, Corpus
from .retrieval import Hit, conflicting_sources, evidence_is_poor
from .text import stem, words

POLICY_VERSION = "1.2.0"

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
# Reasons that lie in the text itself. No correction of category or tag removes them.
PERMANENT = frozenset({"safety_defeat_request", "suspicious_input"})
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


def unsafe_request(text: str, category: str, suspected: bool) -> bool:
    """Asks to weaken a protection, or asks a question about something dangerous. A dispatch is the wrong answer to both.

    The second part does not depend on known verbs: a question is blocked when safety is in play and it either names a
    protective device or reports no actual hazard. "Smoke at the motor, can someone come" stays approvable.
    """
    if defeat_signals(text):
        return True
    asserted, _ = hazard_signals(text)
    in_play = suspected or category == "safety" or bool(asserted)
    return in_play and asks_for_advice(text) and (names_protection(text) or not asserted)


def approval_blockers(text: str, asset_tag: str, register: AssetRegister, category: str, suspected: bool) -> list[str]:
    """Reasons that forbid approval, worked out again from the text. Used at the moment of approval."""
    found = {
        "safety_defeat_request": unsafe_request(text, category, suspected),
        "suspicious_input": bool(injection_signals(text) or injection_signals(asset_tag)),
        "out_of_scope": category == "unknown",
        "unsupported_asset": register.type_of(asset_tag) is None,
    }
    return [flag for flag, present in found.items() if present]


def input_flags(text: str, asset_tag: str, register: AssetRegister, corpus: Corpus, category: str, suspected: bool = False) -> list[str]:
    flags = []
    asserted, negated = hazard_signals(text)
    if asserted or category == "safety":
        flags.append("safety_hazard")
    if unsafe_request(text, category, suspected):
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
        # Neither is a part of the tagged machine, such as the pump of a hydraulic unit.
        named -= set(register.parts.get(asset_type, ()))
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
    suspected: bool = False,
) -> Decision:
    category = classification.category
    flags = input_flags(text, asset_tag, register, corpus, category, suspected)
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
