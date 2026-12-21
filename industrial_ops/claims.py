"""Checks that every technical claim is supported by the passage it cites."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

from .guards import injection_signals
from .retrieval import Hit
from .text import normalise, sentences, stem, terms, words

MIN_SUPPORT = 0.6
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_NEG = {"no", "not", "never", "without"}
_ACTUATION = {stem(w) for w in "restart reset bypass override energize energise disable unlock start open close force".split()}


@dataclass(frozen=True)
class Claim:
    text: str
    chunk_id: str
    quote: str

    def public(self) -> dict[str, Any]:
        return asdict(self)


def claim_problem(claim: Claim, passages: dict[str, str]) -> str | None:
    """Return why a claim is refused, or None when its source supports it."""
    passage = passages.get(claim.chunk_id)
    if passage is None:
        return "unknown_citation"
    quote, body = normalise(claim.quote), normalise(passage)
    if len(quote) < 20 or quote.lower() not in body.lower():
        return "quote_not_in_source"
    wanted = set(terms(claim.text))
    if not wanted or len(wanted & set(terms(quote))) / len(wanted) < MIN_SUPPORT:
        return "unsupported_text"
    if not set(_NUMBER.findall(claim.text)) <= set(_NUMBER.findall(quote)):
        return "unsupported_number"
    if bool(_NEG & set(words(quote))) != bool(_NEG & set(words(claim.text))):
        return "negation_changed"
    if _ACTUATION & set(words(claim.text)) and not _NEG & set(words(claim.text)):
        # Verbatim source sentences may mention these words; paraphrased instructions may not.
        if normalise(claim.text).lower() not in body.lower():
            return "operating_instruction"
    if injection_signals(claim.text):
        return "suspicious_text"
    return None


def extract_claims(text: str, hits: list[Hit], limit: int = 3) -> list[Claim]:
    """Deterministic assessment: the best matching sentence of each strong passage, verbatim."""
    if not hits:
        return []
    query = set(terms(text))
    claims = []
    for hit in hits[:limit]:
        if hit.score < 0.55 * hits[0].score:
            continue
        options = [s for s in sentences(hit.chunk.text) if len(s) >= 40]
        if options:
            best = max(options, key=lambda s: (len(query & set(terms(s))), -options.index(s)))
            claims.append(Claim(best, hit.chunk.chunk_id, best))
    return claims
