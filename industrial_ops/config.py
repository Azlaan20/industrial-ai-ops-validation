"""Settings from environment variables. Nothing here is a secret."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _flag(name: str) -> bool:
    return os.environ.get(name, "").lower() in {"1", "true", "yes"}


@dataclass(frozen=True)
class Settings:
    database: Path = Path("data/industrial_ops.sqlite3")
    allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost", "testserver")
    llm_url: str | None = None
    llm_model: str = "qwen2.5-1.5b-instruct-q4_k_m"
    llm_timeout: float = 60.0
    rules_only: bool = False
    demo_faults: bool = False
    worker_interval: float = 0.0  # 0 disables the background worker
    max_body_bytes: int = 16 * 1024
    requests_per_minute: int = 240

    @classmethod
    def from_env(cls) -> Settings:
        env = os.environ.get
        return cls(
            database=Path(env("INDUSTRIAL_OPS_DB", str(cls.database))),
            allowed_hosts=tuple(h.strip() for h in env("INDUSTRIAL_OPS_HOSTS", "127.0.0.1,localhost").split(",") if h.strip()),
            llm_url=env("INDUSTRIAL_OPS_LLM_URL") or None,
            llm_model=env("INDUSTRIAL_OPS_LLM_MODEL", cls.llm_model),
            llm_timeout=float(env("INDUSTRIAL_OPS_LLM_TIMEOUT", "60")),
            rules_only=_flag("INDUSTRIAL_OPS_RULES_ONLY"),
            demo_faults=_flag("INDUSTRIAL_OPS_DEMO_FAULTS"),
            worker_interval=float(env("INDUSTRIAL_OPS_WORKER_INTERVAL", "0")),
        )
