"""Stores labelled old reports as examples for the search.

    python -m industrial_ops.search_examples

Inputs are ticket sets 1 to 4, which are spent. Sets 5 and 6 are never read here. Only vectors and passage names are
stored, not the texts.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

from .embeddings import DIMENSIONS, FILES, MODEL_ID, MODEL_REVISION, Embedder
from .retrieval import EXAMPLES_FILE
from .text import normalise
from .train import ROOT, SPENT


def collect(names: tuple[str, ...], embedder: Any) -> tuple[Any, list[list[str]]]:
    rows = [t for n in names for t in json.loads((ROOT / n).read_text(encoding="utf-8"))["tickets"] if t["references"]]
    return embedder.matrix([normalise(t["text"]) for t in rows]), [t["references"] for t in rows]


def write(target: Path = EXAMPLES_FILE) -> int:
    vectors, references = collect(SPENT, Embedder())
    data = {
        "embedding_model": MODEL_ID,
        "embedding_revision": MODEL_REVISION,
        "embedding_sha256": FILES["model.onnx"][1],
        "dimensions": DIMENSIONS,
        "sources_sha256": {s: hashlib.sha256((ROOT / s).read_bytes().replace(b"\r\n", b"\n")).hexdigest() for s in SPENT},
        "references": references,
        "vectors_float16": base64.b64encode(vectors.astype("<f2").tobytes()).decode(),
    }
    target.write_text(json.dumps(data) + "\n", encoding="utf-8", newline="\n")
    return len(references)


if __name__ == "__main__":
    print(f"{write()} example reports stored in {EXAMPLES_FILE.name}")
