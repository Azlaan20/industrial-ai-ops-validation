"""Local identities, API tokens, browser sessions and the authorisation matrix."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import uuid
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass

from .database import Database
from .errors import Forbidden, TooManyRequests, Unauthenticated

ROLES = ("operator", "reviewer", "safety_reviewer", "admin", "service")

# The complete matrix. A missing entry means no.
PERMISSIONS: dict[str, frozenset[str]] = {
    "incident:submit": frozenset({"operator", "service"}),
    "incident:read": frozenset({"operator", "reviewer", "safety_reviewer", "admin", "service"}),
    "incident:decide": frozenset({"reviewer", "safety_reviewer"}),
    "incident:decide_safety": frozenset({"safety_reviewer"}),
    "incident:trace": frozenset({"service"}),
    "audit:read": frozenset({"reviewer", "safety_reviewer", "admin"}),
    "metrics:read": frozenset({"operator", "reviewer", "safety_reviewer", "admin"}),
    "jobs:read": frozenset({"reviewer", "safety_reviewer", "admin"}),
    "worker:tick": frozenset({"admin", "service"}),
    "jobs:redrive": frozenset({"admin"}),
    "faults:set": frozenset({"admin"}),
}
SESSION_SECONDS = 8 * 3600
IDLE_SECONDS = 1800
TOKEN_SECONDS = 90 * 86400
_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024}


@dataclass(frozen=True)
class Principal:
    user_id: str
    username: str
    role: str
    via: str
    csrf: str | None = None

    def can(self, permission: str) -> bool:
        return self.role in PERMISSIONS[permission]

    def require(self, permission: str) -> None:
        if not self.can(permission):
            raise Forbidden("Your role does not allow this action.")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${salt.hex()}${hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT).hex()}"


def verify_password(password: str, stored: str) -> bool:
    _, salt, expected = stored.split("$")
    actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), **_SCRYPT)
    return hmac.compare_digest(actual.hex(), expected)


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


class RateLimiter:
    """Sliding window in memory. It protects one local process and resets on restart."""

    def __init__(self, clock: Callable[[], float]):
        self._clock = clock
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, seconds: float, *, record: bool = True) -> None:
        now = self._clock()
        with self._lock:
            events = self._events[key]
            while events and events[0] <= now - seconds:
                events.popleft()
            if len(events) >= limit:
                raise TooManyRequests("Too many requests. Wait a moment and try again.")
            if record:
                events.append(now)
            if len(self._events) > 10_000:
                for stale in [k for k, v in self._events.items() if not v]:
                    del self._events[stale]


class Auth:
    def __init__(self, database: Database, clock: Callable[[], float]):
        self.db = database
        self.clock = clock
        self.limiter = RateLimiter(clock)
        # Verified for unknown names too, so response time does not reveal which names exist.
        self._decoy = hash_password(secrets.token_hex(16))

    def create_user(self, username: str, role: str, password: str | None = None) -> str:
        if role not in ROLES:
            raise ValueError("unknown role")
        if password is not None and len(password) < 16:
            raise ValueError("passwords need at least 16 characters")
        user_id = str(uuid.uuid4())
        with self.db.write() as db:
            db.execute(
                "INSERT INTO users(id,username,role,password_hash,created_at) VALUES(?,?,?,?,?)",
                (user_id, username, role, hash_password(password) if password else None, self.clock()),
            )
        return user_id

    def create_token(self, username: str, label: str, lifetime: float = TOKEN_SECONDS) -> str:
        token = "iop_" + secrets.token_urlsafe(32)
        now = self.clock()
        with self.db.write() as db:
            user = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
            if not user:
                raise ValueError("unknown user")
            db.execute(
                "INSERT INTO api_tokens(token_hash,user_id,label,created_at,expires_at) VALUES(?,?,?,?,?)",
                (_digest(token), user["id"], label, now, now + lifetime),
            )
        return token

    def revoke_tokens(self, username: str) -> int:
        with self.db.write() as db:
            return db.execute(
                "UPDATE api_tokens SET revoked_at=? WHERE revoked_at IS NULL AND user_id=(SELECT id FROM users WHERE username=?)",
                (self.clock(), username),
            ).rowcount

    def deactivate(self, username: str) -> None:
        """Block a person at once. Approvals that they gave and that are not carried out yet lose their effect too."""
        with self.db.write() as db:
            user = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
            if not user:
                raise ValueError("unknown user")
            db.execute("UPDATE users SET active=0 WHERE id=?", (user["id"],))
            db.execute("UPDATE api_tokens SET revoked_at=? WHERE revoked_at IS NULL AND user_id=?", (self.clock(), user["id"]))
            db.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))

    def by_token(self, token: str) -> Principal:
        with self.db.read() as db:
            row = db.execute(
                "SELECT u.id,u.username,u.role FROM api_tokens t JOIN users u ON u.id=t.user_id "
                "WHERE t.token_hash=? AND t.revoked_at IS NULL AND t.expires_at>? AND u.active=1",
                (_digest(token), self.clock()),
            ).fetchone()
        if not row:
            raise Unauthenticated("The access token is not valid.")
        return Principal(row["id"], row["username"], row["role"], "token")

    def login(self, username: str, password: str, address: str) -> tuple[str, Principal]:
        keys = (f"login:{username.lower()}", f"login-address:{address}")
        for key, limit in zip(keys, (5, 20), strict=True):
            self.limiter.check(key, limit, 300, record=False)
        with self.db.read() as db:
            row = db.execute("SELECT * FROM users WHERE username=? AND active=1", (username,)).fetchone()
        stored = row["password_hash"] if row and row["password_hash"] else None
        if not verify_password(password, stored or self._decoy) or stored is None:
            for key, limit in zip(keys, (5, 20), strict=True):
                self.limiter.check(key, limit, 300)
            raise Unauthenticated("The user name or password is not correct.")
        secret, csrf, now = secrets.token_urlsafe(32), secrets.token_urlsafe(24), self.clock()
        with self.db.write() as db:
            db.execute("DELETE FROM sessions WHERE expires_at<=? OR last_seen_at<=?", (now, now - IDLE_SECONDS))
            db.execute("INSERT INTO sessions VALUES(?,?,?,?,?,?)", (_digest(secret), row["id"], csrf, now, now, now + SESSION_SECONDS))
        return secret, Principal(row["id"], row["username"], row["role"], "session", csrf)

    def by_session(self, secret: str) -> Principal:
        now = self.clock()
        with self.db.read() as db:
            row = db.execute(
                "SELECT s.csrf,s.last_seen_at,u.id,u.username,u.role FROM sessions s JOIN users u ON u.id=s.user_id "
                "WHERE s.session_hash=? AND s.expires_at>? AND s.last_seen_at>? AND u.active=1",
                (_digest(secret), now, now - IDLE_SECONDS),
            ).fetchone()
        if not row:
            raise Unauthenticated("Your session has ended. Sign in again.")
        if now - row["last_seen_at"] > 60:
            with self.db.write() as db:
                db.execute("UPDATE sessions SET last_seen_at=? WHERE session_hash=?", (now, _digest(secret)))
        return Principal(row["id"], row["username"], row["role"], "session", row["csrf"])

    def logout(self, secret: str) -> None:
        with self.db.write() as db:
            db.execute("DELETE FROM sessions WHERE session_hash=?", (_digest(secret),))
