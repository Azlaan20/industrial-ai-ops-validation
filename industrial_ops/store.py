"""Incident state machine, decisions, durable jobs and the hash-chained audit log.

    report:  pending_review --reject or work order--> rejected        (never approved)
    order:   pending_review --approve--> approved_for_mock_dispatch --deliver--> mock_dispatched
          |  ^                        |        ^
          |  +--correct (re-assess)   |        +-- redrive (admin) --+
          +--reject--> rejected       +--attempts used up--> dead_letter
          ^                           |
          +------- withdrawn ---------+  the approval is no longer valid at the moment of dispatch

A report in free words cannot be approved. A reviewer can close it with a work order from the closed list in orders.py. That order is a
record of its own and needs the approval of a second person.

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
from typing import Any, Protocol

from .auth import PERMISSIONS, Principal
from .database import Database
from .errors import Conflict, Forbidden, IdempotencyMismatch, NotFound, StaleVersion
from .pipeline import Assessment
from .policy import PERMANENT, SAFETY
from .text import terms

MAX_ATTEMPTS = 4
LEASE_SECONDS = 30.0
APPROVAL_SECONDS = 72 * 3600.0  # an approval that waited longer than this needs a new look
BACKOFF_BASE, BACKOFF_CAP = 2.0, 300.0
DUPLICATE_WINDOW = 24 * 3600
DUPLICATE_SIMILARITY = 0.8
GENESIS = "0" * 64


def iso(value: float | None) -> str | None:
    return None if value is None else datetime.fromtimestamp(value, UTC).isoformat(timespec="milliseconds")


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _order(stored: str | None) -> Any:
    """The stored work order, or None if there is none or the record is damaged."""
    try:
        return json.loads(stored) if stored else None
    except ValueError:
        return None


def backoff(attempt: int, rng: random.Random) -> float:
    """Exponential with full jitter in the upper half, capped."""
    ceiling = min(BACKOFF_CAP, BACKOFF_BASE * 2 ** (attempt - 1))
    return ceiling / 2 + rng.random() * ceiling / 2


def content_hash(row: sqlite3.Row) -> str:
    """What the reviewer saw and agreed to."""
    return hashlib.sha256(
        _json([row[k] for k in ("id", "kind", "summary", "asset", "category", "required_role", "work_order")]).encode()
    ).hexdigest()


class Gate(Protocol):
    """The current rules. `Pipeline` implements it."""

    @property
    def fingerprint(self) -> str: ...

    @property
    def order_fingerprint(self) -> str: ...

    def order_blockers(self, text: str, asset_tag: str, category: str) -> list[str]: ...

    def order_problems(self, order: Any, asset_tag: str) -> list[str]: ...

    def order_text(self, order: dict[str, str], asset_tag: str) -> str: ...

    def assess_order(self, order: dict[str, str], asset_tag: str) -> dict[str, Any]: ...

    def assess(self, text: str, asset_tag: str, *, category: str | None = None, extra_flags: tuple[str, ...] = ()) -> Assessment: ...


class Store:
    """Without a `gate` the store can read and keep records, but it approves nothing and dispatches nothing."""

    def __init__(self, database: Database, clock: Callable[[], float], rng: random.Random | None = None, gate: Gate | None = None):
        self.db = database
        self.clock = clock
        self.gate = gate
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
        d["flags"], d["orderable"] = assessment.get("flags", []), bool(assessment.get("orderable")) and d["status"] == "pending_review"
        d["work_order"] = _order(d["work_order"])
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
                "SELECT id,summary,duplicate_of FROM incidents WHERE kind='report' AND asset=? AND created_at>? AND status<>'rejected' "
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
                "required_role,approvable,abstained,mode,assessment,policy_fingerprint,status,duplicate_of,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending_review',?,?,?)",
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
                    self.gate.fingerprint if self.gate else None,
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
            job = db.execute(
                "SELECT * FROM jobs WHERE incident_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1", (incident_id,)
            ).fetchone()
            incident["job"] = self._job(job) if job else None
            incident["order"] = self._order_for(db, incident_id)
        return incident

    @staticmethod
    def _order_for(db: sqlite3.Connection, report_id: str) -> dict[str, str] | None:
        order = db.execute("SELECT id,status FROM incidents WHERE origin_id=?", (report_id,)).fetchone()
        return dict(order) if order else None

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
            items = [self._incident(r, full=False) for r in rows]
            for item in items:
                item["order"] = self._order_for(db, item["id"])
        return {"items": items, "total": total, "limit": limit, "offset": offset}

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
        work_order: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Approve, reject, correct or answer with a work order. The caller's role, identity and view are all checked here."""
        actor.require("incident:decide")
        if self.gate is None:
            raise Conflict("Decisions need the current policy.")
        now, outdated = self.clock(), False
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
            if action == "approve" and row["kind"] != "order":
                raise Conflict("A report in free words cannot be approved. Close it, or answer it with a work order.")
            if action in ("correct", "order") and row["kind"] != "report":
                raise Conflict("A work order cannot be changed. Reject it and write a new one.")
            if action in ("approve", "order") and row["policy_fingerprint"] != self._rules(row):
                # Assessed under other rules. What the reviewer sees may be wrong, so show the new assessment first.
                self._reassess(db, row, "policy changed since the assessment", now)
                outdated = True
        if outdated:
            raise StaleVersion("The policy changed since this incident was assessed. It was assessed again. Reload it and decide again.")
        with self.db.write() as db:
            row = self._get(db, incident_id)
            if row["status"] != "pending_review" or row["version"] != expected_version:
                raise StaleVersion("The incident changed since you opened it. Reload it and decide again.")
            if action == "approve":
                # Worked out again from the closed list, so a changed or damaged record does not matter.
                if found := self._order_problems(row):
                    raise Conflict(f"This is not a valid work order ({', '.join(found)}). Reject it.")
                if row["origin_id"] and self._get(db, row["origin_id"])["submitted_by"] == actor.user_id:
                    raise Forbidden("You cannot approve the answer to your own report.")
            if action == "order":
                if not json.loads(row["assessment"]).get("orderable"):
                    raise Conflict("Policy does not allow a work order for this report. Handle it outside this system and reject it.")
                if found := self.gate.order_blockers(row["summary"], row["asset"], row["category"]):
                    raise Conflict(f"Today's policy does not allow a work order for this report ({', '.join(found)}). Reject it.")
                if found := self.gate.order_problems(work_order, row["asset"]):
                    raise Conflict(f"This is not a valid work order ({', '.join(found)}).")
            decision_id = str(uuid.uuid4())
            db.execute(
                "INSERT INTO decisions(id,incident_id,incident_version,action,actor_id,actor_role,reason,changes,created_at,"
                "policy_fingerprint,content_hash) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    decision_id,
                    incident_id,
                    expected_version,
                    "reject" if action == "order" else action,
                    actor.user_id,
                    actor.role,
                    reason,
                    _json({"work_order": work_order} if action == "order" else changes or {}),
                    now,
                    self._rules(row),
                    content_hash(row),
                ),
            )
            details: dict[str, Any] = {"decision_id": decision_id, "reason": reason, "role": actor.role, "version": expected_version}
            details["policy_fingerprint"] = self._rules(row)
            if action == "approve":
                db.execute(
                    "INSERT INTO jobs(id,incident_id,decision_id,operation_id,state,max_attempts,next_attempt_at,created_at,updated_at) "
                    "VALUES(?,?,?,?,'queued',?,?,?,?)",
                    (str(uuid.uuid4()), incident_id, decision_id, f"mock-{decision_id}", MAX_ATTEMPTS, now, now, now),
                )
                self._set_status(db, incident_id, "approved_for_mock_dispatch", now)
                self._audit(db, incident_id, "review.approved", actor.username, details)
            elif action == "order":
                assert work_order is not None  # noqa: S101 - checked above
                order_id = self._insert_order(db, actor, f"order-{decision_id}", work_order, row["asset"], "review", incident_id, now)
                self._set_status(db, incident_id, "rejected", now)
                self._audit(db, incident_id, "review.answered_with_order", actor.username, {**details, "order_id": order_id})
            elif action == "reject":
                self._set_status(db, incident_id, "rejected", now)
                self._audit(db, incident_id, "review.rejected", actor.username, details)
            elif action == "correct" and changes:
                a = self._store_assessment(db, row, changes.get("asset") or row["asset"], changes.get("category"), now)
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

    def _rules(self, row: sqlite3.Row) -> str:
        assert self.gate is not None  # noqa: S101 - checked by the callers
        return self.gate.order_fingerprint if row["kind"] == "order" else self.gate.fingerprint

    def _order_problems(self, row: sqlite3.Row) -> list[str]:
        """Checks the stored order against the closed list. Its text must be exactly what the list says."""
        assert self.gate is not None  # noqa: S101 - checked by the callers
        if row["kind"] != "order":
            return ["not_a_work_order"]
        try:
            order = json.loads(row["work_order"])
        except (TypeError, ValueError):
            return ["not_a_work_order"]
        found = self.gate.order_problems(order, row["asset"])
        if not found and row["summary"] != self.gate.order_text(order, row["asset"]):
            found = ["text_does_not_match"]
        return found

    def _insert_order(
        self,
        db: sqlite3.Connection,
        actor: Principal,
        key: str,
        order: dict[str, str],
        asset: str,
        channel: str,
        origin: str | None,
        now: float,
    ) -> str:
        assert self.gate is not None  # noqa: S101 - checked by the callers
        uid, text, a = str(uuid.uuid4()), self.gate.order_text(order, asset), self.gate.assess_order(order, asset)
        values = {k: a[k] for k in ("category", "severity", "route", "required_role", "approvable", "abstained", "mode")} | {
            "id": uid,
            "kind": "order",
            "origin_id": origin,
            "work_order": _json(order),
            "submitted_by": actor.user_id,
            "channel": channel,
            "idempotency_key": key,
            "payload_hash": hashlib.sha256(_json([asset, order]).encode()).hexdigest(),
            "summary": text,
            "asset": asset,
            "assessment": _json(a),
            "policy_fingerprint": self.gate.order_fingerprint,
            "status": "pending_review",
            "created_at": now,
            "updated_at": now,
        }
        db.execute(f"INSERT INTO incidents({','.join(values)}) VALUES({','.join('?' * len(values))})", tuple(values.values()))
        self._audit(
            db, uid, "order.created", actor.username, {"work_order": order, "asset": asset, "origin_id": origin, "channel": channel}
        )
        return uid

    def create_order(self, actor: Principal, *, key: str, order: dict[str, str], asset: str, channel: str) -> tuple[dict[str, Any], bool]:
        """A work order without a report. It needs the approval of another person like any other."""
        actor.require("incident:submit")
        if self.gate is None:
            raise Conflict("Work orders need the current policy.")
        if found := self.gate.order_problems(order, asset):
            raise Conflict(f"This is not a valid work order ({', '.join(found)}).")
        payload_hash = hashlib.sha256(_json([asset, order]).encode()).hexdigest()
        with self.db.write() as db:
            row = db.execute("SELECT * FROM incidents WHERE submitted_by=? AND idempotency_key=?", (actor.user_id, key)).fetchone()
            if row:
                return self._same_request(row, payload_hash), False
            return self._incident(self._get(db, self._insert_order(db, actor, key, order, asset, channel, None, self.clock()))), True

    def _store_assessment(self, db: sqlite3.Connection, row: sqlite3.Row, asset: str, category: str | None, now: float) -> dict[str, Any]:
        """Assess a report again. This may add safety requirements. It cannot take them away."""
        assert self.gate is not None  # noqa: S101 - checked by the callers
        before = set(json.loads(row["assessment"]).get("flags", []))
        # What the text itself asks for stays blocked, whatever the category or tag is changed to.
        a = self.gate.assess(row["summary"], asset, category=category, extra_flags=tuple(sorted(PERMANENT & before))).public()
        # Restricted mode sends everything to the safety reviewer. Only that reason may fall away.
        needed = row["required_role"] == "safety_reviewer" and before & SAFETY != {"restricted_mode"}
        if needed and a["required_role"] != "safety_reviewer":
            a |= {
                "required_role": "safety_reviewer",
                "route": "safety_review",
                "orderable": False,
                "flags": sorted({*a["flags"], "safety_hazard"}),
            }
        columns = {k: a[k] for k in ("category", "severity", "route", "required_role", "approvable", "abstained", "mode")}
        columns |= {"asset": asset, "assessment": _json(a), "policy_fingerprint": self.gate.fingerprint, "updated_at": now}
        assignments = ",".join(f"{k}=?" for k in columns)
        db.execute(f"UPDATE incidents SET {assignments},version=version+1 WHERE id=?", (*columns.values(), row["id"]))  # noqa: S608 - fixed names
        return a

    def _reassess(self, db: sqlite3.Connection, row: sqlite3.Row, why: str, now: float) -> None:
        if row["kind"] == "order":
            problems = self._order_problems(row)
            db.execute(
                "UPDATE incidents SET approvable=?,policy_fingerprint=?,version=version+1,updated_at=? WHERE id=?",
                (not problems, self._rules(row), now, row["id"]),
            )
            self._audit(db, row["id"], "order.checked_again", "policy", {"why": why, "problems": problems, "approvable": not problems})
            return
        corrected = db.execute(
            "SELECT 1 FROM decisions WHERE incident_id=? AND action='correct' AND json_extract(changes,'$.category')=?",
            (row["id"], row["category"]),
        ).fetchone()
        a = self._store_assessment(db, row, row["asset"], row["category"] if corrected else None, now)
        self._audit(
            db,
            row["id"],
            "incident.reassessed",
            "policy",
            {"why": why, "route": a["route"], "flags": a["flags"], "approvable": a["approvable"]},
        )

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
        """Lease the next due job. A lease whose holder died becomes claimable when it expires.

        An approval is checked again here, in the same transaction that hands the job out. If it is no longer valid,
        the job is withdrawn and the incident goes back to review.
        """
        if self.gate is None:
            return None
        now, token = self.clock(), secrets.token_hex(16)
        with self.db.write() as db:
            for row in db.execute(
                "SELECT * FROM jobs WHERE state='leased' AND lease_until<=? AND attempts>=max_attempts", (now,)
            ).fetchall():
                if not self._reconcile(db, row, now):
                    self._bury(db, row, "lease expired on the last attempt", now)
            while row := db.execute(
                "SELECT * FROM jobs WHERE (state='queued' AND next_attempt_at<=?) OR (state='leased' AND lease_until<=?) "
                "ORDER BY next_attempt_at,created_at LIMIT 1",
                (now, now),
            ).fetchone():
                incident = self._get(db, row["incident_id"])
                problem = self._approval_problem(db, row, incident, now)
                if problem is None:
                    break
                if self._reconcile(db, row, now):
                    continue
                self._withdraw(db, row, incident, problem, now)
            if row is None:
                return None
            attempt = row["attempts"] + 1
            db.execute(
                "UPDATE jobs SET state='leased',attempts=?,lease_token=?,lease_owner=?,lease_until=?,updated_at=? WHERE id=?",
                (attempt, token, owner, now + LEASE_SECONDS, now, row["id"]),
            )
            event = "job.recovered" if row["state"] == "leased" else "job.claimed"
            self._audit(db, row["incident_id"], event, owner, {"job_id": row["id"], "attempt": attempt, "decision_id": row["decision_id"]})
            return {
                "id": row["id"],
                "incident_id": row["incident_id"],
                "decision_id": row["decision_id"],
                "lease_token": token,
                "operation_id": row["operation_id"],
                "attempt": attempt,
                "payload": {
                    "asset": incident["asset"],
                    "work_order": json.loads(incident["work_order"]),
                    "action": "create_mock_work_order",
                },
            }

    @staticmethod
    def _decision(db: sqlite3.Connection, job: sqlite3.Row) -> sqlite3.Row:
        found: sqlite3.Row = db.execute(
            "SELECT d.*,u.role AS role_now,u.active FROM decisions d JOIN users u ON u.id=d.actor_id WHERE d.id=?", (job["decision_id"],)
        ).fetchone()
        return found

    def _approval_problem(self, db: sqlite3.Connection, job: sqlite3.Row, incident: sqlite3.Row, now: float) -> str | None:
        """Why this approval no longer counts. Checked when a job is handed out and again inside the transaction that executes it."""
        if self.gate is None:
            return "no current policy"
        d = self._decision(db, job)
        if incident["kind"] != "order":
            return "a report in free words has no valid approval"
        if incident["status"] != "approved_for_mock_dispatch" or d["action"] != "approve" or not incident["approvable"]:
            return "no valid approval"
        if d["content_hash"] != content_hash(incident):
            return "the order changed after the approval"
        if found := self._order_problems(incident):
            return f"today's policy does not allow it ({', '.join(found)})"
        if d["policy_fingerprint"] != self.gate.order_fingerprint:
            return "the policy changed after the approval"
        permission = "incident:decide_safety" if incident["required_role"] == "safety_reviewer" else "incident:decide"
        if not d["active"] or d["role_now"] not in PERMISSIONS[permission]:
            return "the approver is no longer allowed to approve this"
        if now - d["created_at"] > APPROVAL_SECONDS:
            return "the approval is too old"
        return None

    def still_valid(self, db: sqlite3.Connection, job: dict[str, Any]) -> bool:
        """Last check, inside the transaction that executes the operation. A worker that lost its lease gets a no."""
        row, now = self._held(db, job), self.clock()
        return bool(row and row["lease_until"] > now and self._approval_problem(db, row, self._get(db, row["incident_id"]), now) is None)

    def _reconcile(self, db: sqlite3.Connection, job: sqlite3.Row, now: float) -> bool:
        """The receiver already executed this operation and only the answer was lost. Record that instead of doing it again."""
        if not db.execute("SELECT 1 FROM mock_receipts WHERE operation_id=?", (job["operation_id"],)).fetchone():
            return False
        db.execute(
            "UPDATE jobs SET state='delivered',lease_token=NULL,lease_until=NULL,last_error=NULL,updated_at=? WHERE id=?", (now, job["id"])
        )
        self._set_status(db, job["incident_id"], "mock_dispatched", now)
        self._audit(db, job["incident_id"], "job.reconciled", "worker", {"job_id": job["id"], "operation_id": job["operation_id"]})
        return True

    def _withdraw(self, db: sqlite3.Connection, job: sqlite3.Row, incident: sqlite3.Row, why: str, now: float) -> None:
        db.execute(
            "UPDATE jobs SET state='withdrawn',lease_token=NULL,lease_until=NULL,last_error=?,updated_at=? WHERE id=?",
            (why, now, job["id"]),
        )
        self._audit(
            db, job["incident_id"], "approval.withdrawn", "policy", {"job_id": job["id"], "decision_id": job["decision_id"], "why": why}
        )
        if incident["status"] in ("approved_for_mock_dispatch", "dead_letter"):
            self._set_status(db, incident["id"], "pending_review", now)
            self._reassess(db, incident, why, now)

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

    def redrive(self, actor: Principal, job_id: str, reason: str) -> dict[str, Any]:
        """Give a dead job a new set of attempts. It keeps its operation ID. Its approval is checked again at the next claim."""
        actor.require("jobs:redrive")
        now = self.clock()
        with self.db.write() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise NotFound("There is no job with this ID.")
            if row["state"] != "dead_letter":
                raise Conflict("Only dead-letter jobs can be restarted.")
            incident = db.execute("SELECT * FROM incidents WHERE id=?", (row["incident_id"],)).fetchone()
            if self.gate is None:
                raise Conflict("Restarting a job needs the current policy.")
            if found := self._order_problems(incident):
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
