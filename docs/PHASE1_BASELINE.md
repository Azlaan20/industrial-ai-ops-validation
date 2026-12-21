# Phase 1 baseline — validation specification

## Safety case
Every high-risk or uncertain ticket is gated. Approved tickets can only enter a local mock outbox. No industrial protocol client, email client or external webhook exists. Even reviewer approval cannot operate hardware. A bearer API key authorizes local test review; this is **not** a production identity system.

## Controls and tests
- Input schema and path protection: bounded summary and asset tag, no control characters.
- Independent API keys for writer and reviewer; no default working secrets.
- SQLite immediate transaction + unique idempotency key and payload hash prevents duplicate creation or key reuse with mismatched data.
- Review state can be decided once; re-review is rejected; reason required.
- Retry and third-failure dead-letter are deterministic and auditable.
- Audit events append; no application API permits deletion/update of audit rows.
- Citation IDs are source IDs from ten synthetic, versioned manual sections.

## Claim limitations
No genuine Gemini Nano or cloud LLM in this phase. “AI” in the roadmap refers to the later AI integration path; the current baseline is intentionally deterministic. Classification confidence is a heuristic score, not a probability. The 42 labels are constructed for the synthetic baseline; results are not external generalization evidence. Performance numbers measured in this environment are not indicative of industrial throughput.
