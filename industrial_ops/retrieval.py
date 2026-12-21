"""Hybrid ranking: BM25, character trigrams and, when installed, sentence embeddings.

Asset and version filters are explicit metadata checks. All weights were tuned on development tickets.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from typing import Any

from .knowledge_base import Chunk, Corpus
from .text import terms, trigrams

K1, B = 1.4, 0.6
TITLE_WEIGHT = 2
TRIGRAM_WEIGHT = 0.35
DOMAIN_BONUS = 0.5
# Below this share of query information found in the best passage, evidence counts as poor.
MIN_COVERAGE = 0.2
# With embeddings the cosine similarity of the best passage is used instead.
SEMANTIC_WEIGHT = 2.0
MIN_SIMILARITY = 0.48

# Plain-language wording mapped to the vocabulary used in manuals. Query side only.
SYNONYMS = {
    "hot": "overheat temperature",
    "warm": "temperature",
    "heat": "overheat temperature",
    "overheat": "temperature",
    "shake": "vibration",
    "shudder": "vibration",
    "wobble": "vibration",
    "vibrate": "vibration",
    "rattle": "noise looseness",
    "loud": "noise",
    "drip": "leak",
    "puddle": "leak",
    "seep": "leak",
    "ooze": "leak",
    "offline": "communication loss",
    "disconnect": "communication loss",
    "unreachable": "communication loss",
    "dropout": "communication loss",
    "ethernet": "network communication",
    "profinet": "ethernet network communication",
    "stuck": "stick obstruction",
    "jam": "jam",
    "halt": "stop downtime",
    "standstill": "stop downtime",
    "overdue": "preventive interval",
    "grease": "lubrication relubricate",
    "wrong": "mismatch",
    "disagree": "mismatch conflicting",
    "differ": "mismatch conflicting",
    "scratch": "defect",
    "dent": "defect",
    "crack": "defect",
    "firmware": "configuration version",
    "parameter": "configuration",
    "paperwork": "document record",
}


def _synonyms() -> dict[str, list[str]]:
    return {terms(k)[0]: terms(v) for k, v in SYNONYMS.items()}


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float
    bm25: float
    trigram: float
    coverage: float
    similarity: float | None = None

    def public(self, rank: int) -> dict[str, Any]:
        c = self.chunk
        return {
            "rank": rank,
            "chunk_id": c.chunk_id,
            "doc_id": c.doc_id,
            "title": c.title,
            "version": c.version,
            "kind": c.kind,
            "licence": c.licence,
            "source_url": c.source_url,
            "section": c.section,
            "text": c.text,
            "sha256": c.sha256,
            "score": round(self.score, 4),
            "coverage": round(self.coverage, 4),
            "similarity": None if self.similarity is None else round(self.similarity, 4),
        }


class Retriever:
    def __init__(self, corpus: Corpus, embedder: Any = None):
        self.corpus = corpus
        self.embedder = embedder
        self._vectors = (
            {c.chunk_id: embedder.embed(f"{c.section}. {c.text}") for c in corpus.chunks} if embedder else {}
        )
        self._syn = _synonyms()
        self._tf = {
            c.chunk_id: Counter(terms(c.text) + TITLE_WEIGHT * terms(f"{c.title} {c.section}")) for c in corpus.chunks
        }
        self._grams = {c.chunk_id: trigrams(f"{c.section} {c.text}") for c in corpus.chunks}
        self._len = {k: sum(v.values()) for k, v in self._tf.items()}
        self._avg = sum(self._len.values()) / max(1, len(self._len))
        df: Counter[str] = Counter()
        for counts in self._tf.values():
            df.update(counts.keys())
        n = len(corpus.chunks)
        self._idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}
        self._idf_unseen = math.log(1 + (n + 0.5) / 0.5)

    def _query(self, text: str) -> dict[str, float]:
        weights: dict[str, float] = {}
        for term in terms(text):
            weights[term] = 1.0
        for term in list(weights):
            for extra in self._syn.get(term, ()):
                weights.setdefault(extra, 0.6)
        return weights

    def search(
        self,
        text: str,
        asset_type: str | None = None,
        category: str | None = None,
        k: int = 5,
        use_trigrams: bool = True,
        use_semantic: bool = True,
    ) -> list[Hit]:
        vector = self.embedder.embed(text) if self.embedder and use_semantic else None
        query = self._query(text)
        original = set(terms(text))
        grams = trigrams(text)
        total = sum(self._idf.get(t, self._idf_unseen) for t in original) or 1.0
        scored: list[tuple[Chunk, float, float, float, float | None]] = []
        for chunk in self.corpus.chunks:
            if asset_type and "any" not in chunk.asset_types and asset_type not in chunk.asset_types:
                continue
            tf, length = self._tf[chunk.chunk_id], self._len[chunk.chunk_id]
            bm25 = 0.0
            for term, weight in query.items():
                if f := tf.get(term, 0):
                    norm = f + K1 * (1 - B + B * length / self._avg)
                    bm25 += weight * self._idf[term] * f * (K1 + 1) / norm
            if bm25 <= 0 and vector is None:
                continue
            found = {t for t in query if t in tf}
            covered = sum(
                self._idf.get(t, self._idf_unseen)
                for t in original
                if t in found or any(s in found for s in self._syn.get(t, ()))
            )
            dice = 2 * len(grams & self._grams[chunk.chunk_id]) / (len(grams) + len(self._grams[chunk.chunk_id]))
            similarity = None if vector is None else float(vector @ self._vectors[chunk.chunk_id])
            scored.append((chunk, bm25, dice, covered / total, similarity))
        if not scored:
            return []
        top_bm25 = max(s[1] for s in scored) or 1.0
        top_dice = max(s[2] for s in scored) or 1.0
        similar = [s[4] for s in scored if s[4] is not None]
        low, high = (min(similar), max(similar)) if similar else (0.0, 1.0)
        hits = []
        for chunk, bm25, dice, coverage, similarity in scored:
            score = bm25 / top_bm25
            if use_trigrams and similarity is None:
                score += TRIGRAM_WEIGHT * dice / top_dice
            if similarity is not None:
                score += SEMANTIC_WEIGHT * (similarity - low) / ((high - low) or 1.0)
                score /= 1 + SEMANTIC_WEIGHT
            if category and chunk.domain == category:
                score += DOMAIN_BONUS
            hits.append(Hit(chunk, score, bm25, dice, coverage, similarity))
        hits.sort(key=lambda h: (-h.score, h.chunk.chunk_id))
        return hits[:k]


def evidence_is_poor(hits: list[Hit]) -> bool:
    if not hits:
        return True
    similar = [h.similarity for h in hits[:3] if h.similarity is not None]
    if similar:
        return max(similar) < MIN_SIMILARITY
    return max(h.coverage for h in hits[:3]) < MIN_COVERAGE


# A passage is quoted only when it clearly leads the ranking. Otherwise the ranking is shown without claims.
CLAIM_MARGIN = 0.1
CLAIM_SIMILARITY = 0.55
CLAIM_COVERAGE = 0.3


def clear_leader(hits: list[Hit]) -> Hit | None:
    if not hits:
        return None
    first = hits[0]
    if len(hits) > 1 and first.score - hits[1].score < CLAIM_MARGIN:
        return None
    if first.similarity is not None:
        return first if first.similarity >= CLAIM_SIMILARITY else None
    return first if first.coverage >= CLAIM_COVERAGE else None


def conflicting_sources(hits: list[Hit]) -> list[tuple[str, str]]:
    """Pairs in the top three passages whose documents are recorded as contradicting each other."""
    top = [h.chunk for h in hits[:3]]
    return [
        (a.chunk_id, b.chunk_id) for i, a in enumerate(top) for b in top[i + 1 :] if b.doc_id in a.conflicts_with
    ]
