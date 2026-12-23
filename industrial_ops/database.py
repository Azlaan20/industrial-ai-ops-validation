"""SQLite connection handling, migrations, backup and restore."""

from __future__ import annotations

import re
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS = Path(__file__).with_name("migrations")


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # SQLite lets waiting writers poll, and an unlucky one can wait until its timeout. Here they queue up instead.
        # Other processes are still kept apart by SQLite itself.
        self._writer = threading.Lock()

    def _open(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=10000")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        return db

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        db = self._open()
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        """One immediate transaction. Writers are serialised, so check-then-act is safe inside it."""
        with self._writer:
            db = self._open()
            try:
                db.execute("BEGIN IMMEDIATE")
                try:
                    yield db
                except BaseException:
                    db.execute("ROLLBACK")
                    raise
                db.execute("COMMIT")
            finally:
                db.close()

    def migrate(self) -> list[str]:
        applied = []
        with self.read() as db:
            db.execute("PRAGMA journal_mode=WAL")
        with self.write() as db:
            tables = {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables and "schema_migrations" not in tables:
                raise RuntimeError(
                    f"{self.path} belongs to another program or to the Phase 1 starter. Move it away or set INDUSTRIAL_OPS_DB."
                )
            db.execute("CREATE TABLE IF NOT EXISTS schema_migrations(name TEXT PRIMARY KEY)")
            done = {r["name"] for r in db.execute("SELECT name FROM schema_migrations")}
            files = sorted(MIGRATIONS.glob("*.sql"))
            unknown = done - {f.name for f in files}
            if unknown:
                raise RuntimeError(f"database is newer than this program: {sorted(unknown)}")
            for file in files:
                if file.name in done:
                    continue
                for statement in _statements(file.read_text(encoding="utf-8")):
                    db.execute(statement)
                db.execute("INSERT INTO schema_migrations(name) VALUES(?)", (file.name,))
                applied.append(file.name)
        return applied

    def pending_migrations(self) -> list[str]:
        with self.read() as db:
            try:
                done = {r["name"] for r in db.execute("SELECT name FROM schema_migrations")}
            except sqlite3.OperationalError:
                done = set()
        return [f.name for f in sorted(MIGRATIONS.glob("*.sql")) if f.name not in done]

    def backup(self, target: str | Path) -> Path:
        """Consistent copy while the service is running."""
        target = Path(target)
        if target.exists():
            raise FileExistsError(f"{target} already exists")
        target.parent.mkdir(parents=True, exist_ok=True)
        source, copy = self._open(), sqlite3.connect(target)
        try:
            source.backup(copy)
        finally:
            copy.close()
            source.close()
        check_file(target)
        return target

    def restore(self, source: str | Path) -> None:
        """Replace this database. Stop the service first. The caller asks for confirmation."""
        check_file(Path(source))
        origin, target = sqlite3.connect(source), sqlite3.connect(self.path)
        try:
            origin.backup(target)
        finally:
            target.close()
            origin.close()


def check_file(path: Path) -> None:
    if not path.is_file():
        raise FileNotFoundError(path)
    db = sqlite3.connect(path)
    try:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("database file is damaged")
        db.execute("SELECT 1 FROM schema_migrations LIMIT 1")
    finally:
        db.close()


def _statements(script: str) -> Iterator[str]:
    """Split a migration. Uses SQLite's own parser so trigger bodies stay in one piece."""
    buffer = ""
    for part in re.split(r"(?<=;)", script):
        buffer += part
        if sqlite3.complete_statement(buffer):
            yield buffer
            buffer = ""
    if re.sub(r"--[^\n]*", "", buffer).strip():
        raise ValueError("incomplete migration statement")
