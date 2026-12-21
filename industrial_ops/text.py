"""Text normalisation shared by classification, retrieval and claim checks."""

from __future__ import annotations

import re
import unicodedata

TOKEN = re.compile(r"[a-z0-9]+")
STOP = frozenset(
    [
        "a",
        "an",
        "the",
        "is",
        "to",
        "for",
        "in",
        "of",
        "our",
        "it",
        "its",
        "and",
        "with",
        "we",
        "can",
        "at",
        "on",
        "are",
        "be",
        "by",
        "from",
        "this",
        "that",
        "these",
        "those",
        "my",
        "please",
        "how",
        "do",
        "does",
        "did",
        "i",
        "should",
        "was",
        "were",
        "has",
        "have",
        "had",
        "been",
        "being",
        "will",
        "would",
        "could",
        "may",
        "might",
        "or",
        "as",
        "if",
        "but",
        "so",
        "then",
        "than",
        "there",
        "their",
        "they",
        "them",
        "he",
        "she",
        "his",
        "her",
        "you",
        "your",
        "us",
        "what",
        "which",
        "who",
        "when",
        "where",
        "why",
        "about",
        "into",
        "over",
        "under",
        "again",
        "very",
        "just",
        "also",
        "any",
        "some",
        "all",
        "more",
        "most",
        "such",
        "only",
        "own",
        "same",
        "too",
        "s",
        "t",
    ]
)
_INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")


def normalise(value: str) -> str:
    """NFKC, drop zero-width and bidirectional control characters, collapse whitespace."""
    value = unicodedata.normalize("NFKC", value)
    return " ".join(_INVISIBLE.sub("", value).split())


def _fold(value: str) -> str:
    value = normalise(value).lower().replace("\u2019", "'")
    value = re.sub(r"\be[\s-]?stops?\b", "estop", value)
    value = re.sub(r"\bemergency[\s-]stops?\b", "estop", value)
    return re.sub(r"\bnon[\s-]?conform", "nonconform", value)


def stem(token: str) -> str:
    """Small deterministic suffix stripper. Not a linguistic stemmer."""
    if len(token) <= 3 or token.isdigit():
        return token
    if token.endswith("ies"):
        token = token[:-3] + "y"
    elif token.endswith("sses"):
        token = token[:-2]
    elif token.endswith("s") and not token.endswith(("ss", "us", "is")):
        token = token[:-1]
    for suffix in ("ing", "ed", "ly"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 3:
            token = token[: -len(suffix)]
            if len(token) > 3 and token[-1] == token[-2] and token[-1] not in "ls":
                token = token[:-1]
            break
    return token[:-1] if token.endswith("e") and len(token) > 3 else token


def words(value: str) -> list[str]:
    """Stemmed tokens in order, stop words kept. Used for phrase and negation checks."""
    return [stem(t) for t in TOKEN.findall(_fold(value))]


def terms(value: str) -> list[str]:
    """Stemmed tokens without stop words. Used for scoring."""
    return [stem(t) for t in TOKEN.findall(_fold(value)) if t not in STOP]


def trigrams(value: str) -> set[str]:
    grams: set[str] = set()
    for term in terms(value):
        padded = f" {term} "
        grams.update(padded[i : i + 3] for i in range(len(padded) - 2))
    return grams


def sentences(value: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", value) if s.strip()]
