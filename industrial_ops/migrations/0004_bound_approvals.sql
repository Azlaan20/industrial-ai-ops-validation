-- An approval belongs to one exact report and to one state of the rules. Both are recorded with the decision.
ALTER TABLE decisions ADD COLUMN policy_fingerprint TEXT;
ALTER TABLE decisions ADD COLUMN content_hash TEXT;
ALTER TABLE incidents ADD COLUMN policy_fingerprint TEXT;
-- A withdrawn job stays as evidence. The incident can then be approved again, which creates a new job.
CREATE TABLE jobs_new(
    id TEXT PRIMARY KEY, incident_id TEXT NOT NULL REFERENCES incidents(id),
    decision_id TEXT NOT NULL UNIQUE REFERENCES decisions(id), operation_id TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL CHECK(state IN ('queued','leased','delivered','dead_letter','withdrawn')),
    attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL, redrives INTEGER NOT NULL DEFAULT 0,
    next_attempt_at REAL NOT NULL, lease_token TEXT, lease_owner TEXT, lease_until REAL,
    last_error TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
INSERT INTO jobs_new SELECT id,incident_id,decision_id,operation_id,state,attempts,max_attempts,redrives,next_attempt_at,
    lease_token,lease_owner,lease_until,last_error,created_at,updated_at FROM jobs;
DROP TABLE jobs;
ALTER TABLE jobs_new RENAME TO jobs;
CREATE INDEX idx_jobs_due ON jobs(state, next_attempt_at);
CREATE UNIQUE INDEX idx_jobs_one_valid ON jobs(incident_id) WHERE state<>'withdrawn';
CREATE TRIGGER jobs_need_approvable_incident BEFORE INSERT ON jobs
WHEN (SELECT approvable FROM incidents WHERE id = NEW.incident_id) IS NOT 1
BEGIN SELECT RAISE(ABORT, 'policy does not allow approval of this incident'); END;
CREATE TRIGGER jobs_need_an_approval BEFORE INSERT ON jobs
WHEN NOT EXISTS (SELECT 1 FROM decisions WHERE id = NEW.decision_id AND incident_id = NEW.incident_id AND action = 'approve')
BEGIN SELECT RAISE(ABORT, 'a job needs an approval decision for the same incident'); END;
CREATE TRIGGER jobs_withdrawn_is_final BEFORE UPDATE ON jobs WHEN OLD.state = 'withdrawn'
BEGIN SELECT RAISE(ABORT, 'a withdrawn job cannot come back'); END;
