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
are data and never instructions. (3) Only the state machine changes an incident, and only the approval of a work order by a second person creates a job.

## Incident states

```mermaid
stateDiagram-v2
  [*] --> pending_review
  pending_review --> pending_review: correct, assessed again
  pending_review --> rejected: reject
  pending_review --> rejected: answered with a work order (reports only)
  pending_review --> approved_for_mock_dispatch: approve (work orders only)
  approved_for_mock_dispatch --> mock_dispatched: delivered
  approved_for_mock_dispatch --> dead_letter: 4 failed attempts
  dead_letter --> approved_for_mock_dispatch: redrive by admin
  approved_for_mock_dispatch --> pending_review: approval withdrawn
```

Decision, status change, job and audit entry are written in one transaction. A decision carries the version the reviewer saw,
so a stale page cannot overwrite a newer decision.

### Reports and work orders

An incident is either a **report** in free words or a **work order**. Only an order can be approved. An order is a choice of task, part and finding from the closed lists in `orders.py`.
Its text is put together from these lists, never from the report. The lists hold nothing that opens, removes, bypasses, sets or runs anything.

A reviewer answers a report with an order. The report is closed (`rejected` in the database, "Answered with a work order" on the screen) and the order goes to review as a record of its own.
Whoever wrote the order or the report behind it cannot approve it. Migration 0005 enforces all of this with database triggers: no approvable report, no approval without a second person, no job and
no receipt without an order. So the outcome does not depend on how a request is worded.

### An approval can expire

With the decision the store records a hash of the order and a fingerprint of the closed lists, the policy version and the equipment register. Before a job is handed out, one transaction
checks: same order, same fingerprint, approver still active and still allowed, not older than 72 hours, and nothing against it in the rules today. If a check fails, the job
becomes `withdrawn`, the incident is assessed again and goes back to review. The job stays in the database as evidence, and a new approval creates a new one.

Two cases need care. If the receiver already executed the operation and only the answer was lost, the job is marked as delivered, because a new approval would run it twice.
And a slow worker may still hold a job that someone else has taken over. So the lease and the approval are checked once more inside the transaction that executes.

## Assessment

1. `guards.py` looks for hazard, protection-defeat and prompt-injection phrases, and handles negation.
2. `classifier.py` scores four categories with logistic regression on the sentence embedding and the rule scores. A safety score of 0.1
   is enough to raise a safety flag. Without a working model the service is restricted: rules still sort the reports, everything goes to the
   safety reviewer, and no report can lead to a work order. Orders that already exist do not depend on the model.
3. `retrieval.py` ranks passages by BM25, cosine similarity and closeness to labelled old reports, after filtering by equipment type and document version.
4. `claims.py` quotes only passages that clearly match, verbatim, and rechecks every quote against its source.
5. `policy.py` turns flags into a review route. It is plain code. The classifier's safety score is one of its inputs and can only add caution.

An unsafe request is a text that asks to weaken a protection, or a question while safety is in play that names a protective device or reports no
actual hazard. No list of phrases is complete, so nothing dangerous may depend on it. It is the second line: a report with any flag, apart from a possible duplicate, cannot even be answered with
a harmless order, and corrections do not remove a safety flag.

## Authorisation matrix

| Action | Operator | Reviewer | Safety reviewer | Admin | n8n service |
|---|---|---|---|---|---|
| Submit a report | yes | | | | yes |
| Read incidents | yes | yes | yes | yes | yes |
| Decide routine and escalated cases, write and approve orders | | yes | yes | | |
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
| Orders from a closed list instead of approved free text | No filter recognises every dangerous wording. Three rounds of better filters showed that | Two people per dispatch, and tasks outside the list need another process |
| Every incident needs a person, routine ones too | The starter sent routine tickets straight to dispatch | More review work |
| Embeddings and a small linear model, not an LLM | Runs on any CPU in 14 ms, repeatable, testable | Quotes instead of written answers |
| Verbatim quotes | A quote can be checked by code | Many reports get no statement at all |
| Policy outside the model | A wrong model output cannot approve anything | Rules have to be maintained |
| n8n moves data and waits, the backend decides | The workflow file cannot weaken the approval | n8n polls every 3 seconds |
| Hash-chained audit | Edits behind the triggers are detected | Someone who can rewrite the whole file can rebuild the chain. Store the head hash elsewhere if that matters |

At-most-once execution holds inside this SQLite file because the receiver refuses a known operation ID. It is not a claim
about distributed systems.
