-- The simulated downstream system keeps its own record and refuses an operation it has already executed.
CREATE TABLE mock_receipts(
    operation_id TEXT PRIMARY KEY, incident_id TEXT NOT NULL, payload_hash TEXT NOT NULL,
    executed_at REAL NOT NULL, deliveries INTEGER NOT NULL DEFAULT 1
);
