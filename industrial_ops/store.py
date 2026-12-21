"""Transactional SQLite state, idempotency, append-only audit and mock outbox."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import uuid
from typing import Any, Iterator


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=8)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=8000")
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def initialize(self) -> None:
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS tickets(
                    id TEXT PRIMARY KEY, idem_key TEXT NOT NULL UNIQUE,
                    payload_hash TEXT NOT NULL, summary TEXT NOT NULL, asset TEXT NOT NULL,
                    category TEXT NOT NULL, confidence REAL NOT NULL, risk TEXT NOT NULL,
                    status TEXT NOT NULL, rationale TEXT NOT NULL, citations TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id TEXT NOT NULL,
                    event TEXT NOT NULL, actor TEXT NOT NULL, details TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(ticket_id) REFERENCES tickets(id)
                );
                CREATE TABLE IF NOT EXISTS outbox(
                    ticket_id TEXT PRIMARY KEY, attempts INTEGER NOT NULL DEFAULT 0,
                    state TEXT NOT NULL, next_retry_at TEXT, last_error TEXT,
                    FOREIGN KEY(ticket_id) REFERENCES tickets(id)
                );
                CREATE INDEX IF NOT EXISTS idx_tickets_created ON tickets(created_at DESC);
            """)

    @staticmethod
    def to_dict(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        if "citations" in d:
            d["citations"] = json.loads(d["citations"])
        return d

    @staticmethod
    def audit_event(db: sqlite3.Connection, ticket_id: str, event: str, actor: str, details: dict[str, Any]) -> None:
        db.execute("INSERT INTO audit(ticket_id,event,actor,details,created_at) VALUES(?,?,?,?,?)",
                   (ticket_id, event, actor, json.dumps(details, sort_keys=True), utcnow()))

    def create(self, *, key: str, payload_hash: str, summary: str, asset: str, result: Any) -> tuple[dict[str, Any], bool]:
        now = utcnow()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT * FROM tickets WHERE idem_key=?", (key,)).fetchone()
            if previous:
                if previous["payload_hash"] != payload_hash:
                    raise ValueError("idempotency key already used for a different request")
                return self.to_dict(previous), False
            uid = str(uuid.uuid4())
            db.execute("""INSERT INTO tickets
            (id,idem_key,payload_hash,summary,asset,category,confidence,risk,status,rationale,citations,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (uid, key, payload_hash, summary, asset, result.category, result.confidence, result.risk, result.status,
             result.rationale, json.dumps(result.citations), now, now))
            self.audit_event(db, uid, "ticket.created", "system", {"category": result.category, "risk": result.risk, "status": result.status})
            if result.status == "approved_for_mock_dispatch":
                db.execute("INSERT INTO outbox(ticket_id, state) VALUES(?, 'pending')", (uid,))
                self.audit_event(db, uid, "outbox.enqueued", "system", {"mode": "local_mock_only"})
            return self.to_dict(db.execute("SELECT * FROM tickets WHERE id=?", (uid,)).fetchone()), True

    def get(self, ticket_id: str) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone()
            return self.to_dict(row) if row else None

    def list(self, *, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as db:
            if status:
                rows = db.execute("SELECT * FROM tickets WHERE status=? ORDER BY created_at DESC LIMIT ?", (status, limit)).fetchall()
            else:
                rows = db.execute("SELECT * FROM tickets ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
            return [self.to_dict(x) for x in rows]

    def review(self, ticket_id: str, approve: bool, actor: str, reason: str) -> dict[str, Any] | None:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone()
            if not row:
                return None
            if row["status"] != "pending_review":
                raise ValueError("ticket is not awaiting review")
            new = "approved_for_mock_dispatch" if approve else "rejected"
            db.execute("UPDATE tickets SET status=?,updated_at=? WHERE id=?", (new, utcnow(), ticket_id))
            self.audit_event(db, ticket_id, "review.approved" if approve else "review.rejected", actor, {"reason": reason})
            if approve:
                db.execute("INSERT INTO outbox(ticket_id,state) VALUES(?,'pending')", (ticket_id,))
                self.audit_event(db, ticket_id, "outbox.enqueued", "system", {"mode": "local_mock_only"})
            return self.to_dict(db.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone())

    def process_outbox(self, *, simulate_failure: bool = False, max_attempts: int = 3) -> dict[str, Any] | None:
        """Exactly one local mock operation. No network, email, actuator, or industrial side effects."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT o.*, t.status FROM outbox o JOIN tickets t ON o.ticket_id=t.id
                                  WHERE o.state IN ('pending','retry') ORDER BY t.created_at ASC LIMIT 1""").fetchone()
            if row is None:
                return None
            tid, n = row["ticket_id"], row["attempts"] + 1
            if row["status"] != "approved_for_mock_dispatch":
                raise RuntimeError("outbox item lacked approved state")
            if simulate_failure:
                state = "dead_letter" if n >= max_attempts else "retry"
                err = "synthetic downstream outage"
                db.execute("UPDATE outbox SET attempts=?, state=?, last_error=? WHERE ticket_id=?", (n, state, err, tid))
                self.audit_event(db, tid, "outbox." + state, "mock_worker", {"attempts": n, "error": err})
            else:
                state = "delivered_mock"
                db.execute("UPDATE outbox SET attempts=?, state=?, last_error=NULL WHERE ticket_id=?", (n, state, tid))
                db.execute("UPDATE tickets SET status='mock_dispatched', updated_at=? WHERE id=?", (utcnow(), tid))
                self.audit_event(db, tid, "outbox.mock_delivered", "mock_worker", {"attempts": n, "mode": "local_mock_only"})
            return {"ticket_id": tid, "state": state, "attempts": n}

    def audit(self, ticket_id: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as db:
            if ticket_id:
                rows = db.execute("SELECT * FROM audit WHERE ticket_id=? ORDER BY id", (ticket_id,)).fetchall()
            else:
                rows = db.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 200").fetchall()
            return [{**dict(row), "details": json.loads(row["details"])} for row in rows]

    def outbox(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM outbox ORDER BY rowid DESC").fetchall()]
