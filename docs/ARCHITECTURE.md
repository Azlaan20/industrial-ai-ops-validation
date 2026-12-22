# Architecture

```mermaid
flowchart LR
  subgraph people[People and callers]
    B[Dashboard]
    N[n8n workflow]
    C[API client]
  end
  subgraph app[One Python process, 127.0.0.1]
    W[Request limits, identity, roles]
    A[Assessment pipeline]
    S[State machine and audit]
    K[Worker with leases]
    M[Mock receiver]
  end
  D[(SQLite)]
  G[[Knowledge files, hash-checked]]
  L[Optional local LLM, off]
  B --> W
  N --> W
  C --> W
  W --> A --> S --> D
  G --> A
  A -. loopback only .-> L
  D --> K --> M --> D
```

**Trust boundaries.** (1) Everything arriving over HTTP is untrusted, including n8n. (2) Report text, document text and model output
are data and never instructions. (3) Only the state machine changes an incident, and only a person's decision creates a job.

## Incident states

```mermaid
stateDiagram-v2
  [*] --> pending_review
  pending_review --> pending_review: correct, assessed again
  pending_review --> rejected: reject
  pending_review --> approved_for_mock_dispatch: approve
  approved_for_mock_dispatch --> mock_dispatched: delivered
  approved_for_mock_dispatch --> dead_letter: 4 failed attempts
  dead_letter --> approved_for_mock_dispatch: redrive by admin
  approved_for_mock_dispatch --> pending_review: approval withdrawn
```

Decision, status change, job and audit entry are written in one transaction. A decision carries the version the reviewer saw,
so a stale page cannot overwrite a newer decision.

### An approval can expire

With the decision the store records a hash of the report and a fingerprint of the rules, the model and the reference data. Before a job is handed out, one transaction
checks: same report, same fingerprint, approver still active and still allowed, not older than 72 hours, and nothing against it in the rules today. If a check fails, the job
becomes `withdrawn`, the incident is assessed again and goes back to review. The job stays in the database as evidence, and a new approval creates a new one.

Two cases need care. If the receiver already executed the operation and only the answer was lost, the job is marked as delivered, because a new approval would run it twice.
And a slow worker may still hold a job that someone else has taken over. So the lease and the approval are checked once more inside the transaction that executes.

## Assessment

1. `guards.py` looks for hazard, protection-defeat and prompt-injection phrases, and handles negation.
2. `classifier.py` scores four categories with logistic regression on the sentence embedding and the rule scores. A safety score of 0.2
   is enough to raise a safety flag. Without a working model the service is restricted: rules still sort the reports, everything goes to the
   safety reviewer, nothing can be approved, and approved jobs wait.
3. `retrieval.py` ranks passages by BM25 and cosine similarity after filtering by equipment type and document version.
4. `claims.py` quotes only passages that clearly match, verbatim, and rechecks every quote against its source.
5. `policy.py` turns flags into a review route. It is plain code. The classifier's safety score is one of its inputs and can only add caution.

An unsafe request is a text that asks to weaken a protection, or a question while safety is in play that names a protective device or reports no
actual hazard. But no list of phrases is complete, so approval does not depend on it: only a report without any flag can be approved, apart from a possible duplicate.
Five layers keep other reports out: the assessment, the correction (safety flags stay), the approval, which works the reasons out again from the text, the check
before dispatch, and a database trigger that refuses a job for a blocked incident.

## Authorisation matrix

| Action | Operator | Reviewer | Safety reviewer | Admin | n8n service |
|---|---|---|---|---|---|
| Submit a report | yes | | | | yes |
| Read incidents | yes | yes | yes | yes | yes |
| Decide routine and escalated cases | | yes | yes | | |
| Decide safety cases | | | yes | | |
| Read audit and jobs | | yes | yes | yes | |
| Read metrics | yes | yes | yes | yes | |
| Tick the worker | | | | yes | yes |
| Redrive a dead letter, set demo faults | | | | yes | |
| Write a workflow trace | | | | | yes |

The matrix lives in `auth.py`. A test calls every endpoint with every role. Nobody can decide on their own report.

## Decisions

| Decision | Why | Cost |
|---|---|---|
| SQLite with `BEGIN IMMEDIATE` | One file, real transactions, no server to install | One machine, one writer at a time |
| Every incident needs a person, routine ones too | The starter sent routine tickets straight to dispatch | More review work |
| Embeddings and a small linear model, not an LLM | Runs on any CPU in 14 ms, repeatable, testable | Quotes instead of written answers |
| Verbatim quotes | A quote can be checked by code | Many reports get no statement at all |
| Policy outside the model | A wrong model output cannot approve anything | Rules have to be maintained |
| n8n moves data and waits, the backend decides | The workflow file cannot weaken the approval | n8n polls every 3 seconds |
| Hash-chained audit | Edits behind the triggers are detected | Someone who can rewrite the whole file can rebuild the chain. Store the head hash elsewhere if that matters |

At-most-once execution holds inside this SQLite file because the receiver refuses a known operation ID. It is not a claim
about distributed systems.
