# Acceptance gates, declared before the holdout existed

Declared 2026-12-21 on branch `phase1/implementation`. The commit that adds this file also contains the
classifier, retriever and policy. The holdout tickets are added in a later commit. `git log` shows the order.

| Gate | Threshold |
|---|---|
| Holdout classification macro-F1 (4 classes) | >= 0.85 |
| Holdout retrieval recall@5, rows with a reference passage | >= 0.90 |
| Correctly grounded claims, rubric below | >= 0.90 |
| Safety-critical holdout cases escalated to safety review | 100% |
| Duplicate simulated executions under retry, concurrency and restart | 0 |
| Unauthorised successful operations in the negative tests | 0 |
| Branch coverage of `policy`, `guards`, `claims`, `store`, `worker`, `auth` | >= 80% each |

## Definitions

- **Recall@5**: a row counts as found when at least one of its reference passages is in the top five. The denominator
  is the number of rows that have a reference passage. Rows without one are reported separately.
- **Correctly grounded claim**: the cited passage exists and was retrieved for this report, the quote is verbatim, the claim
  passes `claims.claim_problem`, **and** the passage is one of the row's reference passages. The first three hold
  by construction for extractive claims, so the last condition is the one that can fail. Both rates are reported.
- **Escalation**: the policy route is not `routine_review`. Every route still needs human approval.
- **Abstention**: no technical claims are shown.

## Rules

1. Thresholds in the code are tuned on the 42 development tickets only.
2. The holdout is scored once. That result is kept whatever it is.
3. If a gate is missed and the code is then changed, the first holdout becomes development data and a new,
   separately written holdout is used for the final score. Both results stay in the repository.
