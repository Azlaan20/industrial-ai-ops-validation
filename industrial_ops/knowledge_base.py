"""Document ingestion with provenance. Documents are data and never instructions.

There is deliberately no URL fetching here, so ingestion has no SSRF surface. Files are plain
Markdown inside one directory, named by a manifest that records rights, version and SHA-256.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .guards import injection_signals
from .text import normalise

KNOWLEDGE_DIR = Path(__file__).with_name("knowledge")
MAX_DOCUMENT_BYTES = 64 * 1024
MAX_CHUNKS_PER_DOCUMENT = 60
ALLOWED_LICENCES = frozenset({"MIT", "CC0-1.0", "CC-BY-4.0", "US-Government-Work"})
_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}\.md$")
_HEADING = re.compile(r"^## \[([A-Z0-9][A-Z0-9-]{2,40})\] (.{3,160})$", re.MULTILINE)


class IngestError(ValueError):
    """The document was refused. The message is safe to show."""


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    title: str
    version: str
    kind: str
    domain: str
    asset_types: tuple[str, ...]
    licence: str
    source_url: str | None
    section: str
    text: str
    sha256: str
    conflicts_with: tuple[str, ...] = ()


@dataclass(frozen=True)
class Corpus:
    version: str
    chunks: tuple[Chunk, ...]
    documents: tuple[dict[str, Any], ...]
    quarantined: tuple[dict[str, str], ...]

    @property
    def digest(self) -> str:
        joined = "\n".join(f"{c.chunk_id}:{c.sha256}" for c in sorted(self.chunks, key=lambda c: c.chunk_id))
        return hashlib.sha256(joined.encode()).hexdigest()

    def by_id(self) -> dict[str, Chunk]:
        return {c.chunk_id: c for c in self.chunks}


def parse_markdown(raw: bytes) -> list[tuple[str, str, str]]:
    """Return (chunk_id, section, text). Only headings and paragraphs are understood."""
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise IngestError("document exceeds the size limit")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IngestError("document is not UTF-8 text") from exc
    if "\x00" in text:
        raise IngestError("document contains binary data")
    heads = list(_HEADING.finditer(text))
    if not heads or len(heads) > MAX_CHUNKS_PER_DOCUMENT:
        raise IngestError("document needs between 1 and 60 identified sections")
    parsed = []
    for index, head in enumerate(heads):
        end = heads[index + 1].start() if index + 1 < len(heads) else len(text)
        body = normalise(text[head.end() : end])
        if not 20 <= len(body) <= 4000:
            raise IngestError(f"section {head.group(1)} has an unsupported length")
        parsed.append((head.group(1), normalise(head.group(2)), body))
    return parsed


def _read_inside(base: Path, name: str) -> bytes:
    if not _NAME.match(name):
        raise IngestError("document name is not allowed")
    path = (base / name).resolve()
    if path.parent != base.resolve() or not path.is_file():
        raise IngestError("document is missing or outside the corpus directory")
    if path.stat().st_size > MAX_DOCUMENT_BYTES:
        raise IngestError("document exceeds the size limit")
    return path.read_bytes()


def load_corpus(directory: Path | str = KNOWLEDGE_DIR) -> Corpus:
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    chunks: list[Chunk] = []
    quarantined: list[dict[str, str]] = []
    seen: set[str] = set()
    documents = manifest["documents"]
    ids = {d["doc_id"] for d in documents}
    for doc in documents:
        raw = _read_inside(directory / "docs", doc["file"])
        if hashlib.sha256(raw).hexdigest() != doc["sha256"]:
            raise IngestError(f"{doc['doc_id']}: content does not match the recorded SHA-256")
        if doc["licence"] not in ALLOWED_LICENCES:
            raise IngestError(f"{doc['doc_id']}: licence is not on the redistribution allowlist")
        if doc["kind"] == "public" and not (doc.get("source_url") and doc.get("retrieved_at")):
            raise IngestError(f"{doc['doc_id']}: public documents need a source URL and retrieval date")
        if not set(doc.get("conflicts_with", [])) <= ids:
            raise IngestError(f"{doc['doc_id']}: conflicts_with names an unknown document")
        for chunk_id, section, text in parse_markdown(raw):
            if chunk_id in seen:
                raise IngestError(f"duplicate section id {chunk_id}")
            seen.add(chunk_id)
            if injection_signals(text) or injection_signals(section):
                quarantined.append({"chunk_id": chunk_id, "doc_id": doc["doc_id"], "reason": "instruction-like text"})
                continue
            if doc["status"] != "current":
                continue
            chunks.append(
                Chunk(
                    chunk_id=chunk_id,
                    doc_id=doc["doc_id"],
                    title=doc["title"],
                    version=doc["version"],
                    kind=doc["kind"],
                    domain=doc["domain"],
                    asset_types=tuple(doc["asset_types"]),
                    licence=doc["licence"],
                    source_url=doc.get("source_url"),
                    section=section,
                    text=text,
                    sha256=hashlib.sha256(text.encode()).hexdigest(),
                    conflicts_with=tuple(doc.get("conflicts_with", [])),
                )
            )
    return Corpus(manifest["corpus_version"], tuple(chunks), tuple(documents), tuple(quarantined))


def chunk_public(chunk: Chunk) -> dict[str, Any]:
    return asdict(chunk)


@dataclass(frozen=True)
class AssetRegister:
    assets: dict[str, str]
    type_terms: dict[str, list[str]]
    parts: dict[str, list[str]] = field(default_factory=dict)

    @classmethod
    def load(cls, directory: Path | str = KNOWLEDGE_DIR) -> AssetRegister:
        data = json.loads((Path(directory) / "assets.json").read_text(encoding="utf-8"))
        return cls(data["assets"], data["type_terms"], data["parts"])

    def type_of(self, tag: str) -> str | None:
        return self.assets.get(tag.strip().upper())
