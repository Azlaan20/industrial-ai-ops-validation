CREATE TABLE users(
    id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, role TEXT NOT NULL
        CHECK(role IN ('operator','reviewer','safety_reviewer','admin','service')),
    password_hash TEXT, active INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL
);
CREATE TABLE api_tokens(
    token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), label TEXT NOT NULL,
    created_at REAL NOT NULL, expires_at REAL NOT NULL, revoked_at REAL
);
CREATE TABLE sessions(
    session_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), csrf TEXT NOT NULL,
    created_at REAL NOT NULL, last_seen_at REAL NOT NULL, expires_at REAL NOT NULL
);
CREATE TABLE incidents(
    id TEXT PRIMARY KEY, submitted_by TEXT NOT NULL REFERENCES users(id), channel TEXT NOT NULL,
    idempotency_key TEXT NOT NULL, payload_hash TEXT NOT NULL,
    summary TEXT NOT NULL, asset TEXT NOT NULL,
    category TEXT NOT NULL, severity TEXT NOT NULL, route TEXT NOT NULL, required_role TEXT NOT NULL,
    approvable INTEGER NOT NULL, abstained INTEGER NOT NULL, mode TEXT NOT NULL, assessment TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN
        ('pending_review','approved_for_mock_dispatch','rejected','mock_dispatched','dead_letter')),
    version INTEGER NOT NULL DEFAULT 1, duplicate_of TEXT REFERENCES incidents(id), redacted_at REAL,
    created_at REAL NOT NULL, updated_at REAL NOT NULL,
    UNIQUE(submitted_by, idempotency_key)
);
CREATE INDEX idx_incidents_created ON incidents(created_at DESC);
CREATE INDEX idx_incidents_status ON incidents(status, created_at DESC);
CREATE INDEX idx_incidents_asset ON incidents(asset, created_at DESC);
CREATE TABLE decisions(
    id TEXT PRIMARY KEY, incident_id TEXT NOT NULL REFERENCES incidents(id), incident_version INTEGER NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('approve','reject','correct')),
    actor_id TEXT NOT NULL REFERENCES users(id), actor_role TEXT NOT NULL, reason TEXT NOT NULL,
    changes TEXT NOT NULL, created_at REAL NOT NULL, UNIQUE(incident_id, incident_version)
);
-- One job per approval. decision_id makes every simulated execution traceable to a person.
CREATE TABLE jobs(
    id TEXT PRIMARY KEY, incident_id TEXT NOT NULL UNIQUE REFERENCES incidents(id),
    decision_id TEXT NOT NULL UNIQUE REFERENCES decisions(id), operation_id TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL CHECK(state IN ('queued','leased','delivered','dead_letter')),
    attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL, redrives INTEGER NOT NULL DEFAULT 0,
    next_attempt_at REAL NOT NULL, lease_token TEXT, lease_owner TEXT, lease_until REAL,
    last_error TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX idx_jobs_due ON jobs(state, next_attempt_at);
CREATE TABLE audit(
    seq INTEGER PRIMARY KEY AUTOINCREMENT, incident_id TEXT, event TEXT NOT NULL, actor TEXT NOT NULL,
    details TEXT NOT NULL, created_at REAL NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL
);
CREATE INDEX idx_audit_incident ON audit(incident_id, seq);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
CREATE TRIGGER decisions_no_update BEFORE UPDATE ON decisions BEGIN SELECT RAISE(ABORT, 'decisions are final'); END;
CREATE TRIGGER decisions_no_delete BEFORE DELETE ON decisions BEGIN SELECT RAISE(ABORT, 'decisions are final'); END;
