"""Local sentence embeddings on the CPU: BAAI/bge-small-en-v1.5 through ONNX Runtime.

The model files are optional. Without them the pipeline uses the lexical rules and says so.
Files are fetched only by `python -m industrial_ops.cli fetch-model` and are checked by SHA-256.
"""

from __future__ import annotations

import hashlib
import os
import urllib.request
from functools import lru_cache
from pathlib import Path
from typing import Any

MODEL_ID = "BAAI/bge-small-en-v1.5"
MODEL_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
MODEL_LICENCE = "MIT"
DIMENSIONS = 384
MAX_TOKENS = 256
FILES = {
    "model.onnx": ("onnx/model.onnx", "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35", 133093490),
    "tokenizer.json": ("tokenizer.json", "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66", 711396),
}


def model_dir() -> Path:
    configured = os.environ.get("INDUSTRIAL_OPS_EMBEDDING_DIR")
    return Path(configured) if configured else Path(__file__).resolve().parents[1] / "models" / "bge-small-en-v1.5"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def installed(directory: Path | None = None) -> bool:
    directory = directory or model_dir()
    return all((directory / n).is_file() and (directory / n).stat().st_size == size for n, (_, _, size) in FILES.items())


def fetch(directory: Path | None = None) -> Path:
    """Download the pinned revision and refuse anything whose hash differs."""
    directory = directory or model_dir()
    directory.mkdir(parents=True, exist_ok=True)
    for name, (remote, expected, size) in FILES.items():
        target = directory / name
        if target.is_file() and _sha256(target) == expected:
            continue
        url = f"https://huggingface.co/{MODEL_ID}/resolve/{MODEL_REVISION}/{remote}"
        part = target.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=60) as response, part.open("wb") as out:  # noqa: S310 - fixed https URL
            received = 0
            while block := response.read(1 << 20):
                received += len(block)
                if received > size:
                    raise ValueError(f"{name} is larger than expected")
                out.write(block)
        if _sha256(part) != expected:
            part.unlink()
            raise ValueError(f"{name} failed its SHA-256 check")
        part.replace(target)
    return directory


class Embedder:
    def __init__(self, directory: Path | None = None):
        import numpy
        import onnxruntime
        from tokenizers import Tokenizer

        directory = directory or model_dir()
        for name, (_, expected, _) in FILES.items():
            if _sha256(directory / name) != expected:
                raise ValueError(f"{name} failed its SHA-256 check")
        self._np = numpy
        self._tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self._tokenizer.enable_truncation(MAX_TOKENS)
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 2
        self._session = onnxruntime.InferenceSession(
            str(directory / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self._inputs = {i.name for i in self._session.get_inputs()}
        self._cached = lru_cache(maxsize=512)(self._embed)

    def _embed(self, text: str) -> Any:
        encoded = self._tokenizer.encode(text)
        np = self._np
        feed = {
            "input_ids": np.array([encoded.ids], dtype=np.int64),
            "attention_mask": np.array([encoded.attention_mask], dtype=np.int64),
            "token_type_ids": np.array([encoded.type_ids], dtype=np.int64),
        }
        hidden = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
        vector = hidden[0, 0]
        return vector / np.linalg.norm(vector)

    def embed(self, text: str) -> Any:
        """Unit-length vector. Deterministic for one build of ONNX Runtime on one CPU type."""
        return self._cached(text)

    def clear_cache(self) -> None:
        self._cached.cache_clear()

    def matrix(self, texts: list[str]) -> Any:
        return self._np.stack([self.embed(t) for t in texts])


def load_if_available() -> Embedder | None:
    if not installed():
        return None
    try:
        return Embedder()
    except ImportError:
        return None
