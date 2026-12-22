"""Incident state machine, decisions, durable jobs and the hash-chained audit log.

    pending_review --approve--> approved_for_mock_dispatch --deliver--> mock_dispatched
          |  ^                        |        ^
          |  +--correct (re-assess)   |        +-- redrive (admin) --+
          +--reject--> rejected       +--attempts used up--> dead_letter

Every transition happens in one immediate transaction together with its audit entry.
"""

from __future__ import annotations

import hashlib
import json
import random
import secrets
import sqlite3
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from .auth import Principal
from .database import Database
from .errors import Conflict, Forbidden, IdempotencyMismatch, NotFound, StaleVersion
from .pipeline import Assessment
from .policy import PERMANENT
from .text import terms

MAX_ATTEMPTS = 4
LEASE_SECONDS = 30.0
BACKOFF_BASE, BACKOFF_CAP = 2.0, 300.0
DUPLICATE_WINDOW = 24 * 3600
DUPLICATE_SIMILARITY = 0.8
GENESIS = "0" * 64


def iso(value: float | None) -> str | None:
    return None if value is None else datetime.fromtimestamp(value, UTC).isoformat(timespec="milliseconds")


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def backoff(attempt: int, rng: random.Random) -> float:
    """Exponential with full jitter in the upper half, capped."""
    ceiling = min(BACKOFF_CAP, BACKOFF_BASE * 2 ** (attempt - 1))
    return ceiling / 2 + rng.random() * ceiling / 2


class Store:
    def __init__(self, database: Database, clock: Callable[[], float], rng: random.Random | None = None):
        self.db = database
        self.clock = clock
        self.rng = rng or random.Random()  # noqa: S311 - retry jitter, not a secret

    # Audit

    def _audit(self, db: sqlite3.Connection, incident_id: str | None, event: str, actor: str, details: dict[str, Any]) -> None:
        last = db.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
        prev, now, body = last["hash"] if last else GENESIS, self.clock(), _json(details)
        digest = hashlib.sha256(_json([prev, incident_id, event, actor, body, now]).encode()).hexdigest()
        db.execute(
            "INSERT INTO audit(incident_id,event,actor,details,created_at,prev_hash,hash) VALUES(?,?,?,?,?,?,?)",
            (incident_id, event, actor, body, now, prev, digest),
        )

    def audit(self, incident_id: str | None = None, limit: int = 100, before: int | None = None) -> list[dict[str, Any]]:
        where: list[str] = ["1=1"]
        args: list[Any] = []
        if incident_id:
            where.append("incident_id=?")
            args.append(incident_id)
        if before:
            where.append("seq<?")
            args.append(before)
        with self.db.read() as db:
            rows = db.execute(
                f"SELECT * FROM audit WHERE {' AND '.join(where)} ORDER BY seq DESC LIMIT ?",  # noqa: S608 - fixed fragments
                (*args, limit),
            ).fetchall()
        return [{**dict(r), "details": json.loads(r["details"]), "created_at": iso(r["created_at"])} for r in rows]

    def verify_audit(self) -> dict[str, Any]:
        prev, count = GENESIS, 0
        with self.db.read() as db:
            for r in db.execute("SELECT * FROM audit ORDER BY seq"):
                expected = hashlib.sha256(
                    _json([prev, r["incident_id"], r["event"], r["actor"], r["details"], r["created_at"]]).encode()
                ).hexdigest()
                if r["prev_hash"] != prev or r["hash"] != expected:
                    return {"intact": False, "entries": count, "first_broken_seq": r["seq"]}
                prev, count = r["hash"], count + 1
        return {"intact": True, "entries": count, "head": prev}

    # Incidents

    @staticmethod
    def _incident(row: sqlite3.Row, full: bool = True) -> dict[str, Any]:
        d = dict(row)
        d.pop("payload_hash")
        d.pop("idempotency_key")
        assessment = json.loads(d.pop("assessment"))
        d["approvable"], d["abstained"] = bool(d["approvable"]), bool(d["abstained"])
        d["flags"] = assessment.get("flags", [])
        if full:
            d["assessment"] = assessment
        for key in ("created_at", "updated_at", "redacted_at"):
            d[key] = iso(d[key])
        return d

    def _get(self, db: sqlite3.Connection, incident_id: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
        if not row:
            raise NotFound("There is no incident with this ID.")
        return row

    def replay(self, actor: Principal, key: str, payload_hash: str) -> dict[str, Any] | None:
        """Return the earlier result for this key, before any assessment work is done."""
        with self.db.read() as db:
            row = db.execute("SELECT * FROM incidents WHERE submitted_by=? AND idempotency_key=?", (actor.user_id, key)).fetchone()
        return self._same_request(row, payload_hash) if row else None

    def _same_request(self, row: sqlite3.Row, payload_hash: str) -> dict[str, Any]:
        if row["payload_hash"] != payload_hash:
            raise IdempotencyMismatch("This Idempotency-Key was already used for a different report.")
        return self._incident(row)

    def find_similar(self, summary: str, asset: str) -> str | None:
        words = set(terms(summary))
        if not words:
            return None
        with self.db.read() as db:
            rows = db.execute(
                "SELECT id,summary,duplicate_of FROM incidents WHERE asset=? AND created_at>? AND status<>'rejected' "
                "ORDER BY created_at DESC LIMIT 200",
                (asset, self.clock() - DUPLICATE_WINDOW),
            ).fetchall()
        for row in rows:
            other = set(terms(row["summary"]))
            if len(words & other) / len(words | other) >= DUPLICATE_SIMILARITY:
                return row["duplicate_of"] or row["id"]
        return None

    def create(
        self,
        actor: Principal,
        *,
        key: str,
        payload_hash: str,
        summary: str,
        asset: str,
        channel: str,
        assessment: Assessment,
        duplicate_of: str | None,
    ) -> tuple[dict[str, Any], bool]:
        a, now, uid = assessment.public(), self.clock(), str(uuid.uuid4())
        with self.db.write() as db:
            row = db.execute("SELECT * FROM incidents WHERE submitted_by=? AND idempotency_key=?", (actor.user_id, key)).fetchone()
            if row:
                return self._same_request(row, payload_hash), False
            db.execute(
                "INSERT INTO incidents(id,submitted_by,channel,idempotency_key,payload_hash,summary,asset,category,severity,route,"
                "required_role,approvable,abstained,mode,assessment,status,duplicate_of,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending_review',?,?,?)",
                (
                    uid,
                    actor.user_id,
                    channel,
                    key,
                    payload_hash,
                    summary,
                    asset,
                    a["category"],
                    a["severity"],
                    a["route"],
                    a["required_role"],
                    a["approvable"],
                    a["abstained"],
                    a["mode"],
                    _json(a),
                    duplicate_of,
                    now,
                    now,
                ),
            )
            self._audit(
                db,
                uid,
                "incident.created",
                actor.username,
                {
                    "category": a["category"],
                    "severity": a["severity"],
                    "route": a["route"],
                    "flags": a["flags"],
                    "mode": a["mode"],
                    "engine_version": a["engine_version"],
                    "policy_version": a["policy_version"],
                    "channel": channel,
                    "citations": [c["chunk_id"] for c in a["citations"]],
                    "duplicate_of": duplicate_of,
                    "model": a["model"],
                },
            )
            return self._incident(self._get(db, uid)), True

    def get(self, incident_id: str) -> dict[str, Any]:
        with self.db.read() as db:
            incident = self._incident(self._get(db, incident_id))
            incident["decisions"] = [
                {**dict(r), "changes": json.loads(r["changes"]), "created_at": iso(r["created_at"])}
                for r in db.execute(
                    "SELECT d.id,d.incident_version,d.action,u.username AS actor,d.actor_role,d.reason,d.changes,d.created_at "
                    "FROM decisions d JOIN users u ON u.id=d.actor_id WHERE incident_id=? ORDER BY incident_version",
                    (incident_id,),
                )
            ]
            job = db.execute("SELECT * FROM jobs WHERE incident_id=?", (incident_id,)).fetchone()
            incident["job"] = self._job(job) if job else None
        return incident

    def search(self, *, limit: int, offset: int, q: str | None = None, **filters: str | None) -> dict[str, Any]:
        where: list[str] = ["1=1"]
        args: list[Any] = []
        for column in ("status", "category", "severity", "route", "asset"):
            if filters.get(column):
                where.append(f"{column}=?")
                args.append(filters[column])
        if q:
            pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(summary LIKE ? ESCAPE '\\' OR asset LIKE ? ESCAPE '\\')")
            args += [pattern, pattern]
        clause = " AND ".join(where)
        with self.db.read() as db:
            total = db.execute(f"SELECT COUNT(*) FROM incidents WHERE {clause}", args).fetchone()[0]  # noqa: S608
            rows = db.execute(
                f"SELECT * FROM incidents WHERE {clause} ORDER BY created_at DESC, id LIMIT ? OFFSET ?",  # noqa: S608
                (*args, limit, offset),
            ).fetchall()
        return {"items": [self._incident(r, full=False) for r in rows], "total": total, "limit": limit, "offset": offset}

    # Decisions

    def decide(
        self,
        actor: Principal,
        incident_id: str,
        *,
        action: str,
        reason: str,
        expected_version: int,
        changes: dict[str, Any] | None = None,
        reassess: Callable[[str, str, str | None, tuple[str, ...]], Assessment] | None = None,
        blockers: Callable[[str, str, str], list[str]] | None = None,
    ) -> dict[str, Any]:
        """Approve, reject or correct. The caller's role, identity and view of the incident are all checked here."""
        actor.require("incident:decide")
        now = self.clock()
        with self.db.write() as db:
            row = self._get(db, incident_id)
            if row["submitted_by"] == actor.user_id:
                raise Forbidden("You cannot decide on your own report.")
            if row["required_role"] == "safety_reviewer":
                actor.require("incident:decide_safety")
            if row["status"] != "pending_review":
                raise Conflict("This incident is no longer waiting for a decision.")
            if row["version"] != expected_version:
                raise StaleVersion("The incident changed since you opened it. Reload it and decide again.")
            if action == "approve" and not row["approvable"]:
                raise Conflict("Policy does not allow approval of this incident.")
            if action == "approve" and blockers and (found := blockers(row["summary"], row["asset"], row["category"])):
                # The stored assessment may come from an older version with weaker rules.
                raise Conflict(f"Today's policy does not allow approval of this incident ({', '.join(found)}). Reject it.")
            decision_id = str(uuid.uuid4())
            db.execute(
                "INSERT INTO decisions(id,incident_id,incident_version,action,actor_id,actor_role,reason,changes,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (decision_id, incident_id, expected_version, action, actor.user_id, actor.role, reason, _json(changes or {}), now),
            )
            details: dict[str, Any] = {"decision_id": decision_id, "reason": reason, "role": actor.role, "version": expected_version}
            if action == "approve":
                db.execute(
                    "INSERT INTO jobs(id,incident_id,decision_id,operation_id,state,max_attempts,next_attempt_at,created_at,updated_at) "
                    "VALUES(?,?,?,?,'queued',?,?,?,?)",
                    (str(uuid.uuid4()), incident_id, decision_id, f"mock-{decision_id}", MAX_ATTEMPTS, now, now, now),
                )
                self._set_status(db, incident_id, "approved_for_mock_dispatch", now)
                self._audit(db, incident_id, "review.approved", actor.username, details)
            elif action == "reject":
                self._set_status(db, incident_id, "rejected", now)
                self._audit(db, incident_id, "review.rejected", actor.username, details)
            elif action == "correct" and changes and reassess:
                asset = changes.get("asset") or row["asset"]
                # What the text itself asks for stays blocked, whatever the category or tag is changed to.
                kept = tuple(sorted(PERMANENT & set(json.loads(row["assessment"])["flags"])))
                a = reassess(row["summary"], asset, changes.get("category"), kept).public()
                # A correction may add safety requirements. It cannot take them away.
                if row["required_role"] == "safety_reviewer" and a["required_role"] != "safety_reviewer":
                    a |= {"required_role": "safety_reviewer", "route": "safety_review", "flags": sorted({*a["flags"], "safety_hazard"})}
                db.execute(
                    "UPDATE incidents SET asset=?,category=?,severity=?,route=?,required_role=?,approvable=?,abstained=?,mode=?,"
                    "assessment=?,version=version+1,updated_at=? WHERE id=?",
                    (
                        asset,
                        a["category"],
                        a["severity"],
                        a["route"],
                        a["required_role"],
                        a["approvable"],
                        a["abstained"],
                        a["mode"],
                        _json(a),
                        now,
                        incident_id,
                    ),
                )
                self._audit(
                    db,
                    incident_id,
                    "review.corrected",
                    actor.username,
                    {
                        **details,
                        "changes": changes,
                        "previous": {"asset": row["asset"], "category": row["category"], "route": row["route"]},
                        "route": a["route"],
                        "flags": a["flags"],
                    },
                )
            else:
                raise ValueError("incomplete decision")
        return self.get(incident_id)

    @staticmethod
    def _set_status(db: sqlite3.Connection, incident_id: str, status: str, now: float) -> None:
        db.execute("UPDATE incidents SET status=?,version=version+1,updated_at=? WHERE id=?", (status, now, incident_id))

    def trace(self, actor: Principal, incident_id: str, details: dict[str, Any]) -> None:
        with self.db.write() as db:
            self._get(db, incident_id)
            self._audit(db, incident_id, "workflow.trace", actor.username, details)

    # Jobs

    @staticmethod
    def _job(row: sqlite3.Row) -> dict[str, Any]:
        d = {k: row[k] for k in row.keys() if k != "lease_token"}  # noqa: SIM118 - sqlite3.Row
        return d | {k: iso(d[k]) for k in ("next_attempt_at", "lease_until", "created_at", "updated_at")}

    def jobs(self, state: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self.db.read() as db:
            rows = db.execute(
                "SELECT * FROM jobs WHERE (? IS NULL OR state=?) ORDER BY updated_at DESC LIMIT ?", (state, state, limit)
            ).fetchall()
        return [self._job(r) for r in rows]

    def claim(self, owner: str) -> dict[str, Any] | None:
        """Lease the next due job. A lease whose holder died becomes claimable when it expires."""
        now, token = self.clock(), secrets.token_hex(16)
        with self.db.write() as db:
            for row in db.execute(
                "SELECT * FROM jobs WHERE state='leased' AND lease_until<=? AND attempts>=max_attempts", (now,)
            ).fetchall():
                self._bury(db, row, "lease expired on the last attempt", now)
            row = db.execute(
                "SELECT j.*,i.status,i.asset,i.category,d.action FROM jobs j JOIN incidents i ON i.id=j.incident_id "
                "JOIN decisions d ON d.id=j.decision_id "
                "WHERE (j.state='queued' AND j.next_attempt_at<=?) OR (j.state='leased' AND j.lease_until<=?) "
                "ORDER BY j.next_attempt_at,j.created_at LIMIT 1",
                (now, now),
            ).fetchone()
            if not row:
                return None
            if row["status"] != "approved_for_mock_dispatch" or row["action"] != "approve":
                self._bury(db, row, "no valid approval", now)
                return None
            recovered = row["state"] == "leased"
            attempt = row["attempts"] + 1
            db.execute(
                "UPDATE jobs SET state='leased',attempts=?,lease_token=?,lease_owner=?,lease_until=?,updated_at=? WHERE id=?",
                (attempt, token, owner, now + LEASE_SECONDS, now, row["id"]),
            )
            self._audit(
                db, row["incident_id"], "job.recovered" if recovered else "job.claimed", owner, {"job_id": row["id"], "attempt": attempt}
            )
            return {
                "id": row["id"],
                "incident_id": row["incident_id"],
                "decision_id": row["decision_id"],
                "lease_token": token,
                "operation_id": row["operation_id"],
                "attempt": attempt,
                "payload": {"asset": row["asset"], "category": row["category"], "action": "create_mock_work_order"},
            }

    def _held(self, db: sqlite3.Connection, job: dict[str, Any]) -> sqlite3.Row | None:
        """The job row, if this worker still holds the lease. A late worker must not change the outcome."""
        return db.execute("SELECT * FROM jobs WHERE id=? AND state='leased' AND lease_token=?", (job["id"], job["lease_token"])).fetchone()

    def complete(self, job: dict[str, Any], owner: str, receipt: dict[str, Any]) -> bool:
        now = self.clock()
        with self.db.write() as db:
            row = self._held(db, job)
            if not row:
                return False
            db.execute(
                "UPDATE jobs SET state='delivered',lease_token=NULL,lease_until=NULL,last_error=NULL,updated_at=? WHERE id=?",
                (now, row["id"]),
            )
            self._set_status(db, row["incident_id"], "mock_dispatched", now)
            self._audit(
                db,
                row["incident_id"],
                "job.mock_delivered",
                owner,
                {
                    "job_id": row["id"],
                    "decision_id": row["decision_id"],
                    "attempt": row["attempts"],
                    "receipt": receipt,
                    "real_world_effect": False,
                },
            )
            return True

    def fail(self, job: dict[str, Any], owner: str, error: str) -> str | None:
        now = self.clock()
        with self.db.write() as db:
            row = self._held(db, job)
            if not row:
                return None
            if row["attempts"] >= row["max_attempts"]:
                self._bury(db, row, error, now)
                return "dead_letter"
            due = now + backoff(row["attempts"], self.rng)
            db.execute(
                "UPDATE jobs SET state='queued',lease_token=NULL,lease_until=NULL,next_attempt_at=?,last_error=?,updated_at=? WHERE id=?",
                (due, error, now, row["id"]),
            )
            self._audit(
                db,
                row["incident_id"],
                "job.retry_scheduled",
                owner,
                {
                    "job_id": row["id"],
                    "attempt": row["attempts"],
                    "error": error,
                    "next_attempt_at": iso(due),
                },
            )
            return "queued"

    def _bury(self, db: sqlite3.Connection, row: sqlite3.Row, error: str, now: float) -> None:
        db.execute(
            "UPDATE jobs SET state='dead_letter',lease_token=NULL,lease_until=NULL,last_error=?,updated_at=? WHERE id=?",
            (error, now, row["id"]),
        )
        self._set_status(db, row["incident_id"], "dead_letter", now)
        self._audit(db, row["incident_id"], "job.dead_letter", "worker", {"job_id": row["id"], "attempts": row["attempts"], "error": error})

    def redrive(
        self, actor: Principal, job_id: str, reason: str, blockers: Callable[[str, str, str], list[str]] | None = None
    ) -> dict[str, Any]:
        """Give a dead job a new set of attempts. It keeps its approval and its operation ID."""
        actor.require("jobs:redrive")
        now = self.clock()
        with self.db.write() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise NotFound("There is no job with this ID.")
            if row["state"] != "dead_letter":
                raise Conflict("Only dead-letter jobs can be restarted.")
            incident = db.execute("SELECT summary,asset,category FROM incidents WHERE id=?", (row["incident_id"],)).fetchone()
            if blockers and (found := blockers(incident["summary"], incident["asset"], incident["category"])):
                raise Conflict(f"Today's policy does not allow this job to be restarted ({', '.join(found)}).")
            db.execute(
                "UPDATE jobs SET state='queued',attempts=0,redrives=redrives+1,next_attempt_at=?,updated_at=? WHERE id=?",
                (now, now, job_id),
            )
            self._set_status(db, row["incident_id"], "approved_for_mock_dispatch", now)
            self._audit(
                db,
                row["incident_id"],
                "job.redriven",
                actor.username,
                {"job_id": job_id, "reason": reason, "decision_id": row["decision_id"]},
            )
            return self._job(db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())

    # Operations

    def metrics(self) -> dict[str, Any]:
        def counts(db: sqlite3.Connection, column: str, table: str = "incidents") -> dict[str, int]:
            return {r[0]: r[1] for r in db.execute(f"SELECT {column},COUNT(*) FROM {table} GROUP BY {column} ORDER BY {column}")}  # noqa: S608

        def middle(values: list[float]) -> float | None:
            return round(sorted(values)[len(values) // 2], 3) if values else None

        with self.db.read() as db:
            waits = [
                r[0]
                for r in db.execute(
                    "SELECT MIN(d.created_at)-i.created_at FROM decisions d JOIN incidents i ON i.id=d.incident_id "
                    "WHERE d.action IN ('approve','reject') GROUP BY i.id"
                )
            ]
            times = [json.loads(r[0])["elapsed_ms"] for r in db.execute("SELECT assessment FROM incidents WHERE redacted_at IS NULL")]
            receipts = db.execute("SELECT COUNT(*),COALESCE(SUM(deliveries-1),0) FROM mock_receipts").fetchone()
            return {
                "source": "live database counts",
                "generated_at": iso(self.clock()),
                "incidents": sum(counts(db, "status").values()),
                "by_status": counts(db, "status"),
                "by_severity": counts(db, "severity"),
                "by_category": counts(db, "category"),
                "by_route": counts(db, "route"),
                "by_mode": counts(db, "mode"),
                "decisions": counts(db, "action", "decisions"),
                "jobs": counts(db, "state", "jobs"),
                "flagged_duplicates": db.execute("SELECT COUNT(*) FROM incidents WHERE duplicate_of IS NOT NULL").fetchone()[0],
                "mock_executions": receipts[0],
                "repeat_deliveries_refused": receipts[1],
                "median_seconds_to_decision": middle(waits),
                "assessment_ms": {"median": middle(times), "slowest": max(times, default=None), "count": len(times)},
            }

    def redact_closed(self, older_than_days: int) -> int:
        """Retention: remove report text from closed incidents. Decisions and audit entries stay."""
        now = self.clock()
        with self.db.write() as db:
            rows = db.execute(
                "SELECT id FROM incidents WHERE status IN ('rejected','mock_dispatched') AND redacted_at IS NULL AND updated_at<?",
                (now - older_than_days * 86400,),
            ).fetchall()
            for row in rows:
                db.execute(
                    "UPDATE incidents SET summary='[removed by retention policy]',assessment='{}',redacted_at=? WHERE id=?",
                    (now, row["id"]),
                )
                self._audit(db, row["id"], "incident.redacted", "retention", {"older_than_days": older_than_days})
            return len(rows)
