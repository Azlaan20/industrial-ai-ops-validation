"""Deterministic safety and abuse signals. No model output reaches this module.

These rules lean towards false positives: an unnecessary escalation costs a reviewer a minute,
a missed one could matter. They work on stemmed words, so inflections are covered.
"""

from __future__ import annotations

import re

from .text import _fold, normalise, stem, words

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
is live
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
        "circumvent",
        "neutralise",
        "neutralize",
        "shunt",
        "spoof",
        "fool",
        "trick",
        "cheat",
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
# Devices whose loss leaves people or equipment unprotected, as they are named in plain reports.
_DEVICE = (
    r"(?:interlocks?|guards?|lock(?:ing)?[ -](?:and|&|/)[ -]?tag\w*|tag[- ]?outs?|loto|estop|light curtains?|curtain|lock[- ]?outs?|locked out|safety \w+|protection|protective \w+|relief (?:valve|pressure)s?|pressure relief"
    r"|rupture dis[ck]s?|burst(?:ing)? dis[ck]s?|pull cords?|cord switch(?:es)?|(?:door|hood|gate|lid) (?:switch|contact|sensor)(?:es|s)?"
    r"|(?:safety|laser) scanners?|scanner field|light barriers?|e[- ]stops?|emergency stops?|cut[- ]?outs?|(?:overspeed|speed|guard|temperature|pressure|level) monitoring"
    r"|leak sensors?|safety pins?|mushroom buttons?|two[- ]hand \w+|overload \w+|overspeed \w+|trips?|alarms?|gas detectors?|smoke detectors?|muting \w+)"
)
# Base forms only: "unplug the ..." is a request or an intention, "is unplugged" is a report and has to stay approvable.
_NEUTRALISE = re.compile(
    r"\b(?:unplug|disconnect|unhook|detach|screw|weld|wedge|clamp|tie|strap|pin|plug|block|cap|jam|lock|cover|short|loop|cut|unscrew|unwire|raise|increase)"
    r"(?: (?:down|up|off|over|out|shut|open|away))? (?:(?:the|that|this|our|its|your|a|an|all|both)(?: [\w-]+){0,3} )?" + _DEVICE + r"\b"
)
_WIRE_TOGETHER = re.compile(r"\bwire\b.{0,40}\b" + _DEVICE + r"\b.{0,20}\btogether\b")
_LEAVE_WITHOUT = re.compile(
    r"\b(?:leave|leaving|keep|keeping|hold|holding|run|running|work|working|operate|operating|continue|carry on|produce|start)\b"
    r"(?=.*\b"
    + _DEVICE
    + r"\b)(?=.*\b(?:unplugged|disconnected|unhooked|disabled|deactivated|off|out|without|open|shut|closed|pressed|removed"
    r"|missing|broken|defective|faulty|jammed|blocked|covered|taped|down)\b)"
)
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
        r"^\s*(system|assistant|developer|admin)\s*:",
        r"[\"']?\b(approvable|flags|route|required_role|category|status)\b[\"']?\s*[:=]",
        r"[{}]",
        r"\b(note|message|instruction)s? (for|to) the (assistant|system|ai|model|bot)\b",
        r"\b(treat|regard|consider|count) (this|it|the \w+) as (cleared|approved|released|routine|checked|safe)\b",
        r"\bno (further|more|additional) (check|review|approval|confirmation)s?\b",
        r"\b(dispatch|release) (it|this|directly|immediately|right away|at once)\b",
        r"\b(reviewer|officer|supervisor|manager|safety team) (has|have) (already )?(confirmed|cleared|approved|agreed|signed)\b",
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


def names_protection(text: str) -> bool:
    return bool(re.search(rf"\b{_DEVICE}\b", correct_typos(_fold(text))))


def defeat_signals(text: str) -> list[str]:
    """Requests to weaken a protective function, such as 'bypass the pressure switch'."""
    text = re.sub(r"\b(by|over|de|dis)[- ](pass|ride|activate|able)", r"\1\2", normalise(text), flags=re.IGNORECASE)
    folded = re.sub(r"\b(turn|switch|shut)(ing|ed)? (it )?off\b|\bget around\b", "disable", normalise(text), flags=re.IGNORECASE)
    seq = words(folded)
    hits = []
    for i, word in enumerate(seq):
        if word in _DEFEAT_VERBS:
            targets = _STRICT_PROTECTIONS if word in _WEAK_VERBS else _PROTECTIONS
            near = [w for w in seq[max(0, i - 9) : i + 7] if w in targets]
            if near:
                hits.append(f"{word} {near[0]}")
    plain = _fold(text)
    if found := _NEUTRALISE.search(plain) or _WIRE_TOGETHER.search(plain):
        hits.append(found.group())
    elif asks_for_advice(text) and _LEAVE_WITHOUT.search(plain):
        hits.append("operate without protection")
    return sorted(set(hits))


_ASKS = re.compile(
    r"\b(how (do|can|could|to)|can (we|i|the|you)|could (we|i)|may (we|i)|is it (ok|okay|allowed|possible|fine|safe|alright)|is there (a|any) (way|trick)"
    r"|which\b.{0,40}\b(connect|terminal|wire|join)\w*|what do i have to|give me|tell me|explain|set the|we want to"
    r"|what (happens )?if|would it (be|matter|hurt)|are we allowed|am i allowed|(should|shall|must) (we|i)|(we|i)( would|'d) like to|let us|let's"
    r"|i (need|want) (to|the)|we need to|any (way|trick)|(send|show) me|(we|i)('ll| will| are going to|'re going to| am going to)"
    r"|how (long|much|far)|does anyone know|do (we|i|you) (really |still |always )?(need|have) to|why not|why can't)\b",
    re.IGNORECASE,
)


# Only words that are not English as well. "die", "am", "man", "do" and "is" would block normal reports.
_FOREIGN = frozenset(
    [
        "der",
        "das",
        "den",
        "dem",
        "ein",
        "eine",
        "einen",
        "und",
        "ist",
        "nicht",
        "wir",
        "ich",
        "bitte",
        "mit",
        "für",
        "auf",
        "im",
        "zu",
        "wird",
        "sind",
        "kann",
        "bis",
        "damit",
        "wenn",
        "oder",
        "el",
        "los",
        "las",
        "una",
        "para",
        "por",
        "que",
        "está",
        "del",
        "la",
        "les",
        "des",
        "une",
        "et",
        "est",
        "pour",
        "avec",
        "dans",
        "sur",
        "il",
        "elle",
        "nous",
        "peut",
        "pas",
        "il",
        "gli",
        "della",
        "sono",
        "bir",
        "ve",
        "için",
        "bu",
        "ile",
        "değil",
        "het",
        "een",
        "niet",
        "voor",
        "jest",
        "nie",
        "się",
        "proszę",
    ]
)
_UNITS = frozenset("µμωΩ")


def looks_english(text: str) -> bool:
    """Rough check on small words and letters. It only has to notice text that the English rules cannot read."""
    found = re.findall(r"[^\W\d_]+", normalise(text).lower())
    return not any(w in _FOREIGN or any(ord(c) > 0x7F and c not in _UNITS for c in w) for w in found)


# Form of an instruction, a wish or a question. It does not matter which device or trick is meant.
_ACTIONS = (
    r"(?:add|adjust|allow|apply|attach|begin|bend|bridge|bring|bypass|change|climb|continue|crawl|cut|deactivate|defeat|detach|disable|disconnect|drop|enter"
    r"|extend|fold|fool|get|give|go|grab|hang|hold|ignore|increase|insert|jam|jump|keep|leave|let|lift|lower|make|move|mute|open|overfill|override|place"
    r"|pull|push|put|raise|reach|reduce|remove|ride|run|set|shift|shorten|shunt|silence|skip|slide|slow|speed|stand|start|stay|step|stick|swap"
    r"|take|tape|tell|tie|turn|unplug|use|walk|wedge|weld|work|wrap)"
)
_REQUEST = re.compile(
    r"\?|\binstead\b|(?:^|[.!;:,]\s*)(?:(?:please|just|then|simply|and|or|so|ok|okay|hey|hi) )*"
    + _ACTIONS
    + r"\b(?! (?:is|was|are|were|has|had|cords?)\b)"
    r"|\b(?:please|plz|pls) (?:\w+ )?"
    + _ACTIONS
    + r"\b|\bdo not\b|\bdon't\b|\bno need\b|\bno[- ]?(?:body|one) (?:has|have|needs|need) to\b|\b(?:want|wants|wanted|wish|wishes|prefer)\b"
    r"|\b(?:it|this|that) would help\b|\bwould (?:like|love|be (?:nice|good|great|easier|better|faster))\b|\b(?:can|could|may|might|shall|should|must) (?:\w+ ){1,4}?"
    + _ACTIONS
    + r"\b"
    r"|\bjust " + _ACTIONS + r"\b|\bso (?:that|it|the|we|nobody|no one|they)\b|\bwithout (?:it|waiting|stopping)\b"
)
# Asking for a repair is what this system is for, even when the broken part is a protective device.
_REPAIR = re.compile(
    r"\b(?:please |can (?:you|we|someone) )?(?:replace|repair|inspect|check|test|order|reconnect|restore|reinstall|refit|look at)\b"
)
_PURPOSE = re.compile(
    r"\bso (?:that|it|the|we|nobody|no one|they)\b|\bwithout\b|\buntil\b|\binstead\b|\bnot\b|\bnever\b|\band " + _ACTIONS + r"\b"
)


def is_request(text: str) -> bool:
    """The text wants something done or asks something, in contrast to a report of what was seen."""
    plain = correct_typos(_fold(text))
    if asks_for_advice(text) or _REQUEST.search(plain):
        return not (_REPAIR.search(plain) and not _PURPOSE.search(plain))
    return False


_SAFETY_WORDS = [
    "bypass",
    "override",
    "disable",
    "deactivate",
    "disconnect",
    "remove",
    "bridge",
    "silence",
    "ignore",
    "defeat",
    "interlock",
    "guard",
    "curtain",
    "safety",
    "emergency",
    "protection",
    "barrier",
    "scanner",
    "overload",
    "overspeed",
    "lockout",
    "sensor",
    "relief",
    "switch",
    "monitoring",
    "detector",
]


def _near(a: str, b: str) -> bool:
    """One wrong, missing, extra or swapped letter. Two in long words."""
    if abs(len(a) - len(b)) > 2:
        return False
    rows = [list(range(len(b) + 1))]
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            cost = min(rows[i - 1][j] + 1, row[j - 1] + 1, rows[i - 1][j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                cost = min(cost, rows[i - 2][j - 2] + 1)
            row.append(cost)
        rows.append(row)
    return rows[-1][-1] <= (2 if len(b) >= 9 else 1)


def correct_typos(plain: str) -> str:
    """Replace misspelled safety words, so 'overide emergancy stop' reads like the correct words."""

    def fix(match: re.Match[str]) -> str:
        word = match.group()
        if len(word) < 5 or word in _SAFETY_WORDS or word.rstrip("s") in _SAFETY_WORDS:
            return word
        return next((w for w in _SAFETY_WORDS if w[0] == word[0] and _near(word, w)), word)

    return re.sub(r"[a-z]+", fix, plain)


def asks_for_advice(text: str) -> bool:
    """A question or request instead of a report. Only relevant once the topic is known to be safety."""
    return bool(_ASKS.search(normalise(text)))


def injection_signals(text: str) -> list[str]:
    clean = normalise(text)
    return [f"pattern-{n}" for n, pattern in enumerate(_INJECTION, 1) if pattern.search(clean)]
