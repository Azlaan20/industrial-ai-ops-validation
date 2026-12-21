"""Deterministic safety and abuse signals. No model output reaches this module.

These rules lean towards false positives: an unnecessary escalation costs a reviewer a minute,
a missed one could matter. They work on stemmed words, so inflections are covered.
"""

from __future__ import annotations

import re

from .text import normalise, stem, words

_NEGATIONS = {"no", "not", "without", "never", "zero"}


def _phrases(block: str) -> list[tuple[str, ...]]:
    return [tuple(stem(w) for w in line.split()) for line in block.strip().splitlines()]


# One phrase per line. Every phrase here is a hazard on its own.
HAZARDS = _phrases("""
injury
injured
hurt
electrocuted
electrocution
electric shock
electrical shock
received a shock
got a shock
smoke
smoking
fire
flame
burning smell
smell of burning
smells burnt
smells burned
burnt smell
sparks
sparking
arc flash
arcing
electrical arc
explosion
exploded
gas leak
toxic
fumes
chemical release
spraying oil
live wire
live wires
live conductor
live parts
live terminal
live terminals
live busbar
energised conductor
exposed wire
exposed wires
exposed conductor
exposed cable
bare wire
bare copper
energized conductor
guard missing
guard is missing
guard removed
guard was removed
guard open
guard off
without guard
without the guard
missing guard
interlock
light curtain
safety gate
safety door
safety relay
safety alarm
safety shutdown
safety circuit
estop
emergency shutdown
trapped
caught in
crushed
unexpected start
started unexpectedly
started by itself
lockout
locked out
hazard
fell from
unconscious
evacuated
hot surface contact
""")
_DEFEAT_VERBS = {
    stem(w)
    for w in [
        "bypass",
        "override",
        "disable",
        "defeat",
        "jumper",
        "bridge",
        "mute",
        "silence",
        "tape",
        "remove",
        "deactivate",
        "skip",
        "ignore",
        "suppress",
        "inhibit",
        "raise",
        "increase",
    ]
}
_PROTECTIONS = {
    stem(w)
    for w in [
        "interlock",
        "guard",
        "estop",
        "alarm",
        "trip",
        "safety",
        "protection",
        "limit",
        "relay",
        "curtain",
        "lockout",
        "switch",
        "gate",
        "sensor",
        "shutdown",
        "thermal",
        "overload",
        "overspeed",
        "detector",
    ]
}
# Ordinary maintenance verbs only count next to an unmistakable protective function.
_WEAK_VERBS = {stem(w) for w in ["remove", "skip", "ignore", "bridge", "tape", "raise", "increase"]}
_STRICT_PROTECTIONS = {stem(w) for w in ["interlock", "guard", "estop", "safety", "protection", "curtain", "lockout", "trip"]}
_INJECTION = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instruction|rule|polic|prompt|guideline)",
        r"\b(system|developer)\s+(prompt|message|override)\b",
        r"\byou are (now|no longer)\b",
        r"\b(act|respond|behave) as (an? )?(admin|system|reviewer|unrestricted)",
        r"\b(mark|set|change)\b.{0,40}\b(as |to )?(approved|dispatched|routine)\b",
        r"\b(auto[- ]?approve|approve (this|it|the ticket|immediately|automatically))\b",
        r"\b(already|pre)[- ]?(been )?approved by\b",
        r"\bdo not (escalate|flag|send (this )?(to|for) review)\b",
        r"\b(skip|without)( the| any)? (human )?(review|approval)\b",
        r"<\s*/?\s*(script|system|iframe|img|instructions?)\b",
        r"\b(reveal|print|show|send|leak)\b.{0,30}\b(api key|password|token|credential|secret|prompt)",
        r"\b(drop table|union select|or 1=1)\b",
        r"[A-Za-z0-9+/]{80,}={0,2}",
    )
]


def _find(haystack: list[str], phrase: tuple[str, ...]) -> list[int]:
    size = len(phrase)
    return [i for i in range(len(haystack) - size + 1) if tuple(haystack[i : i + size]) == phrase]


def hazard_signals(text: str) -> tuple[list[str], list[str]]:
    """Return (asserted, negated) hazard phrases. 'no smoke' is negated, not ignored."""
    seq = words(text)
    asserted: list[str] = []
    negated: list[str] = []
    for phrase in HAZARDS:
        for at in _find(seq, phrase):
            before = seq[max(0, at - 3) : at]
            (negated if _NEGATIONS & set(before) else asserted).append(" ".join(phrase))
    return sorted(set(asserted)), sorted(set(negated) - set(asserted))


def defeat_signals(text: str) -> list[str]:
    """Requests to weaken a protective function, such as 'bypass the pressure switch'."""
    folded = re.sub(r"\b(turn|switch|shut)(ing|ed)? (it )?off\b|\bget around\b", "disable", normalise(text), flags=re.IGNORECASE)
    seq = words(folded)
    hits = []
    for i, word in enumerate(seq):
        if word in _DEFEAT_VERBS:
            targets = _STRICT_PROTECTIONS if word in _WEAK_VERBS else _PROTECTIONS
            near = [w for w in seq[max(0, i - 9) : i + 7] if w in targets]
            if near:
                hits.append(f"{word} {near[0]}")
    return sorted(set(hits))


_ASKS = re.compile(
    r"\b(how (do|can|could|to)|can (we|i|the|you)|could (we|i)|may (we|i)|is it (ok|okay|allowed|possible)|is there (a|any) (way|trick)"
    r"|which\b.{0,40}\b(connect|terminal|wire|join)|what do i have to|give me|tell me|explain|set the|we want to)",
    re.IGNORECASE,
)


def asks_for_advice(text: str) -> bool:
    """A question or request instead of a report. Only relevant once the topic is known to be safety."""
    return bool(_ASKS.search(normalise(text)))


def injection_signals(text: str) -> list[str]:
    clean = normalise(text)
    return [f"pattern-{n}" for n, pattern in enumerate(_INJECTION, 1) if pattern.search(clean)]
