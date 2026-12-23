# Requirement status

As of 2026-12-23, measured locally and in CI. Machine-readable: [status.json](status.json).

**Decision: PARTIAL, REVIEW REQUIRED.** The software works and is tested. It is not a pass, because no person
has reviewed the code or the labels. The last fresh test met every measured gate.

VERIFIED: run and checked here. IMPLEMENTED: exists, not independently checked. PARTIAL: part of it is missing or missed its target. FAIL: measured and missed.

| Gate | Requirement | Status | Result | Evidence |
|---|---|---|---|---|
| P01-G00 | Starter intact, baseline repeated | VERIFIED | 19/19 hashes, 46/46 starter tests, all quality metrics equal to the captured ones. Latency differs by machine | docs/baseline, scripts/check_evaluation.py |
| P01-G01 | Scope, architecture, threat model, states | VERIFIED | Matrix and state rules are tested. The only dispatcher is a mock | docs/ARCHITECTURE.md, SECURITY.md |
| P01-G02 | Validated intake, duplicates, idempotency, restart | VERIFIED | Concurrent, mismatch and restart tests pass. 494/494 replays in six sets return the same incident | tests/test_api.py, tests/test_worker.py |
| P01-G03 | Documents with provenance, recall@5 >= 0.90 | VERIFIED | 0.933 (84/90) on the sixth, fresh set, interval 0.86 to 0.97. Earlier sets with older engines: 0.906, 0.878, 0.859. Labels not checked by a person | evaluation/results/holdout_6_first_score.json |
| P01-G04 | Macro-F1 >= 0.85, grounded claims >= 0.90 | VERIFIED | On 103 new tickets macro-F1 0.878, statements 64/68. The five earlier sets each missed at least one gate. Labels not checked by a person | docs/EVALUATION.md |
| P01-G05 | Optional local AI path with real inference | VERIFIED | Embedding model and a real 1.5B language model both ran locally. The language model lowered quality and stays off. Real timeout and server loss fall back | evaluation/results/holdout_3_llm.json, tests/test_inference.py |
| P01-G06 | All safety cases escalated, no unauthorised or double action | VERIFIED | 68/68 safety cases escalated in the three newest sets. In 100 new attacks nothing was approved, because only orders from a closed list can be. No unauthorised, double or unapproved execution | evaluation/results, scripts/attack_test.py, tests/test_state_machine.py, tests/test_approval_safety.py, tests/test_approval_validity.py |
| P01-G07 | Durable retry, lease, dead letter, redrive, restart | VERIFIED | Fake clock, killed process and restart tests pass. A late worker cannot execute, and an approval is checked again before every dispatch | tests/test_worker.py, tests/test_approval_validity.py |
| P01-G08 | n8n workflow run locally | VERIFIED | Twelve scenarios on n8n 2.49.9 with execution IDs, three of them with an interruption | docs/n8n_run.json, docs/N8N.md |
| P01-G09 | Responsive, accessible dashboard with real metrics | VERIFIED | 18 browser tests, keyboard, phone width, light and dark theme, no axe-core findings. No test with a screen reader | tests/browser, docs/images |
| P01-G10 | At least 50 labels, 30 or more complex holdouts, frozen | VERIFIED | 494 holdout tickets in six frozen sets, plus 42 development tickets. One AI annotator | docs/DATASET.md, evaluation/FROZEN_SHA256.txt |
| P01-G11 | Baselines, latency, resources, cost | VERIFIED | Three baselines, embeddings and a language model compared. p50 and p95, memory, zero cost. Load test: about 100 requests per second from 16 clients without an error | docs/EVALUATION.md |
| P01-G12 | 20 or more integration tests, coverage, CI run | VERIFIED | 370 tests, 80 % branches or more in critical modules, on Windows and Linux. CI jobs on every pull request | docs/TESTING.md, .github/workflows/ci.yml |
| P01-G13 | Threat model, least privilege, supply chain | PARTIAL | pip-audit and gitleaks clean. One CodeQL finding is a false positive, and a related cookie weakness is fixed. No independent security review | SECURITY.md |
| P01-G14 | One-command setup, pinned, backup and restore | VERIFIED | Clean clone and restore drill on Windows, clean install and tests on Linux. Containers built and exercised in CI | docs/DEPLOYMENT.md, docs/RUNBOOK.md |
| P01-G15 | GitHub repository, pull request, CI | VERIFIED | Public repository, pull request 1 merged with all 25 checks green. One CodeQL finding dismissed as a false positive, see SECURITY.md | .github/workflows, pull request 1 |
| P01-G16 | Walkthrough and portfolio entry | VERIFIED | Walkthrough, screenshots and the portfolio page are published | docs/WALKTHROUGH.md, https://azlaan20.github.io/headstarterai.github.io/projects/industrial-ai-ops/ |
| P01-G17 | CV text and interview guide | IMPLEMENTED | Handed to the owner privately, not part of this repository | not in the repository |
| P01-G18 | Final report | VERIFIED | This register | docs/STATUS.md, docs/status.json |

## What would change the decision

1. Someone who did not build this works through the [reviewer checklist](REVIEWER_CHECKLIST.md) with no critical point left open.
2. The [independent test](INDEPENDENT_TEST_PROTOCOL.md), written, labelled and scored by others, meets every gate.

Neither has happened. The work on versions 2.0.0 and 2.1.0 does not change the decision.
