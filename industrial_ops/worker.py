"""Mock dispatcher. The only thing it can do is write a row into `mock_receipts`.

Delivery is at-least-once. The receiver refuses an operation ID it already knows, so an operation is
executed at most once in the simulation. This is a guarantee of one SQLite file, not of a distributed system.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
from collections.abc import Callable
from typing import Any

from .database import Database
from .store import Store

Check = Callable[[sqlite3.Connection], bool]
log = logging.getLogger("industrial_ops.worker")


class DeliveryFailed(Exception):
    pass


class LeaseLost(Exception):
    """The job was withdrawn or taken over between the claim and the delivery."""


class WorkerCrash(BaseException):
    """Test and demo only: the process dies after delivery and before it records the result."""


class MockReceiver:
    def __init__(self, database: Database, clock: Callable[[], float]):
        self.db = database
        self.clock = clock
        self._fault: str | None = None
        self._remaining = 0

    def set_fault(self, mode: str | None, count: int = 0) -> None:
        self._fault, self._remaining = mode, count

    def _next_fault(self) -> str | None:
        if self._fault and self._remaining > 0:
            self._remaining -= 1
            return self._fault
        return None

    def deliver(self, operation_id: str, incident_id: str, payload: dict[str, Any], still_valid: Check | None = None) -> dict[str, Any]:
        """`still_valid` runs in the same transaction as the execution, so nothing can change in between."""
        fault = self._next_fault()
        if fault == "fail":
            raise DeliveryFailed("simulated downstream outage")
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        with self.db.write() as db:
            known = db.execute("SELECT * FROM mock_receipts WHERE operation_id=?", (operation_id,)).fetchone()
            if known:
                if known["payload_hash"] != digest:
                    raise DeliveryFailed("operation ID reused with a different payload")
                db.execute("UPDATE mock_receipts SET deliveries=deliveries+1 WHERE operation_id=?", (operation_id,))
            else:
                if still_valid and not still_valid(db):
                    raise LeaseLost
                db.execute(
                    "INSERT INTO mock_receipts(operation_id,incident_id,payload_hash,executed_at) VALUES(?,?,?,?)",
                    (operation_id, incident_id, digest, self.clock()),
                )
        if fault == "crash_after_receipt":
            raise WorkerCrash
        return {"operation_id": operation_id, "already_known": bool(known)}


class Worker:
    def __init__(self, store: Store, receiver: MockReceiver, owner: str = "worker-1"):
        self.store, self.receiver, self.owner = store, receiver, owner
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def tick(self) -> dict[str, Any] | None:
        """Process at most one due job."""
        job = self.store.claim(self.owner)
        if job is None:
            return None
        result = {"job_id": job["id"], "incident_id": job["incident_id"], "attempt": job["attempt"]}
        try:
            receipt = self.receiver.deliver(
                job["operation_id"], job["incident_id"], job["payload"], lambda db: self.store.still_valid(db, job)
            )
        except LeaseLost:
            return result | {"state": "lease_lost"}
        except DeliveryFailed as exc:
            return result | {"state": self.store.fail(job, self.owner, str(exc)) or "lease_lost"}
        return result | {"state": "delivered" if self.store.complete(job, self.owner, receipt) else "lease_lost"}

    def start(self, interval: float) -> None:
        self._thread = threading.Thread(target=self._run, args=(interval,), name=self.owner, daemon=True)
        self._thread.start()

    def _run(self, interval: float) -> None:
        while not self._stop.is_set():
            try:
                busy = self.tick()
            except WorkerCrash:
                log.warning("simulated worker crash; the lease will expire and the job will be recovered")
                busy = None
            except Exception:
                log.exception("worker tick failed")
                busy = None
            if not busy:
                self._stop.wait(interval)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
