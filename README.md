# Industrial AI Operations & Validation Workflow — Phase 1 baseline

**Status: working local proof of concept, NOT production-ready or a deployed cloud service.**

A fully synthetic industrial maintenance/quality/safety ticket pipeline with deterministic lexical classification (a transparent baseline, **not an LLM**), source-cited local manual retrieval, mandatory human review for safety/uncertainty, an append-only SQLite event audit, idempotent API submissions, and a local **mock** dispatch worker with retry/dead-letter states. The app cannot connect to real plants, actuators, email systems or paid AI APIs.

## Quick start (Python 3.11+)

```bash
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\\Scripts\\activate
python -m pip install -e '.[test]'
export INDUSTRIAL_OPS_WRITE_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export INDUSTRIAL_OPS_REVIEWER_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export INDUSTRIAL_OPS_DB="./data/industrial_ops.sqlite3"
uvicorn industrial_ops.api:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>, paste the two local keys into the dashboard. Keys stay in browser memory only. API docs at <http://127.0.0.1:8000/docs>.

**Windows PowerShell:**

```powershell
py -m venv .venv
.venv\\Scripts\\Activate.ps1
python -m pip install -e '.[test]'
$env:INDUSTRIAL_OPS_WRITE_KEY = python -c "import secrets; print(secrets.token_urlsafe(32))"
$env:INDUSTRIAL_OPS_REVIEWER_KEY = python -c "import secrets; print(secrets.token_urlsafe(32))"
$env:INDUSTRIAL_OPS_DB = ".\\data\\industrial_ops.sqlite3"
uvicorn industrial_ops.api:app --host 127.0.0.1 --port 8000
```

**Docker Compose (local only):** Create a `.env` file with independently generated 20+ character `INDUSTRIAL_OPS_WRITE_KEY` and `INDUSTRIAL_OPS_REVIEWER_KEY`, then `docker compose up --build`. Only localhost port 8000 is published.

## Engineering workflow

1. Submit an equipment tag and a synthetic report. Writer API key and a new `Idempotency-Key` are required.
2. Lexical classifier selects `maintenance`, `quality`, `safety`, or `unknown`. A heuristic confidence and retrieval sources from 10 synthetic manuals are recorded.
3. All safety-sensitive, keyword-sensitive, unknown, low-confidence, or unsupported requests enter `pending_review`. The reviewer key authorizes approval or rejection with documented rationale.
4. Approved/routine requests enter an SQLite outbox. Worker success changes state to `mock_dispatched`. Simulated failures retry up to three times before `dead_letter`.
5. Every transition adds an audit event. **Approval never actuates equipment**, and `mock_dispatched` never sends a real request.

No network fetching of documentation and no answer generation. Citation excerpts are from committed synthetic manual paragraphs. Retrieval is lexical matching, so citations should not be treated as proof the full response is applicable to real equipment.

## Run tests and evaluation

```bash
python -m pytest -q
python -m industrial_ops.evaluate
```

`fixtures/labeled_tickets.json` contains 42 synthetic labeled examples across four categories. Report macro-F1 versus a first-keyword baseline, retrieval recall@3 for rows with reference IDs, review/abstention rate, and p50/p95 local classification/retrieval time. These numbers represent this synthetic fixture only; they do not establish accuracy on real industrial text. See `docs/evaluation.json` for a captured environment-specific run.

## Architecture

- `industrial_ops/engine.py`: deterministic rule baseline, retrieval, risk gates.
- `industrial_ops/store.py`: transactional SQLite, append-only audit and mock outbox.
- `industrial_ops/api.py`: FastAPI endpoints, header API keys for writer and reviewer.
- `industrial_ops/index.html`: responsive local dashboard with ticket/review workflow.
- `industrial_ops/evaluate.py`: offline evaluation against 42 labeled synthetic examples.
- `fixtures/`: 10 fully synthetic document sections and labeled examples.
- `tests/`: unit, API, authorization, idempotency, review and retry cases.

## Security limitations

This is a **localhost developer demonstration**, not production auth. API keys are shared bearer secrets (not user identities), and the GET `/` dashboard is public; APIs enforce separate writer/reviewer keys. No user management, HTTPS termination, per-user authorizations, distributed rate limiting, retention policy, observability backend, cross-device collaboration, RAG prompt-injection evaluations, or cloud deployment is implemented. Do not expose it on a public interface. Do not use real confidential maintenance tickets or manuals.

SQLite WAL provides atomic local transactions; it is not a distributed queue. Worker retries are immediate in the demo; there is no scheduling, leasing, automatic retry backoff, dead-letter recovery or exactly-once external delivery guarantee. Idempotency applies to creation requests using a supplied key, not arbitrary business operations.

## Roadmap to full Phase 1

- Source-licensed public manuals with versioned provenance, safe ingestion and tests.
- Optional locally executed LLM/RAG system with explicit deterministic baseline comparison and defensible citations.
- At least 30 **independently authored/annotated** complex test tickets, label adjudication, injection and unsupported-request evaluation.
- Retrieval failure/groundedness metrics, confidence calibration/abstention criteria and experimental error analysis.
- Real human identity and role-based API authentication, shared rate limits, privacy/retention, production-grade backup and migration strategy.
- Time-based retry scheduling, durable lease/claim model, idempotent receivers and replay/redrive tools.
- Documented n8n export if included, with tests against real n8n; browser end-to-end testing and video demonstration.
- Verify exact dependency hashes, SBOM, CodeQL configuration, CI, staged deployment and clean-checkout reproduction.

**License note:** synthetic documents and authored code in this starter are intended as an independent demonstration. Confirm licensing before combining with external documents or employers' material.
