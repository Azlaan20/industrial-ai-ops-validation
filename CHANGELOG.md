# Changelog

## 2.1.0, 2026-12-23

- The two rule drafts behind the first runs of the unsafe wordings were rebuilt from the recorded edits and give the recorded results again ([how](evaluation/first_runs/README.md))
- Engine 3.2.0: the search also uses 236 labelled old reports (sets 1 to 4) as examples. A passage moves up when an old report that belongs to it is close to the new one.
  On a new sixth set of 103 tickets: recall@5 84 of 90 = 0.933 (engine 3.1.0 on the same set: 0.844), statements 64 of 68 = 0.941, macro-F1 0.878, all 24 safety cases escalated. All gates met for the first time.
- Classifier, safety rules, policy and approval are unchanged. Both attack sets repeated: 0 of 100 unsafe requests approved.
- The language model comparison was repeated from a clean copy. On set 5 it gave the same answers. It stays off.
- Results of engine 3.1.0 kept in `evaluation/results/engine_3.1.0`.

## 2.0.0, 2026-12-23

- **Breaking: a report in free words can no longer be approved.** A reviewer answers it with a work order from a closed list (task, part, finding), and a second person approves the order.
  New: decision `order`, `POST /api/v1/orders`, fields `kind`, `work_order`, `order` and `origin_id`. Migration 0005 enforces it with database triggers and withdraws old approvals.
- Reason: filters had let 24 of 40 and then 3 of 40 new unsafe requests through. In 100 new attacks through the interface nothing was approved.
- Engine 3.1.0: classifier trained on all spent sets, stricter quotes, the passage behind an escalation is always shown. Two new test sets: macro-F1 0.916, all 22 hazards escalated, statements 48 of 50
  right. Retrieval missed its gate with 0.859.
- Fixed: under load a write could fail with an internal error (1 of 2,999 requests). Writers now wait in line, and a busy database answers 503 with a hint to try again.
- Fixed: a damaged work order in the database no longer makes the page fail.
- n8n is tested with interruptions: killed while waiting, service restarted, copies at once. Nothing was lost or delivered twice.
- Dashboard, online demo, n8n workflow and load test use work orders. Policy 2.0.0. Results of 2.3.0 kept in `evaluation/results/engine_2.3.0`.

## 1.3.0, 2026-12-22

- Security fix: an approved job was delivered even if the report, the approver's rights or the rules had changed since. An approval now belongs to one exact report,
  one person and one state of the rules (migration 0004). All of it is checked again when the job is handed out, and once more in the transaction that executes it.
  If something changed, the job is withdrawn and the incident goes back to review. Approvals expire after 72 hours.
- Security fix: without the embedding model, or when it fails or is damaged, nothing can be approved and approved jobs wait. Before, keyword rules alone decided.
- Only a report without any flag can be approved, apart from a possible duplicate. Searching for unsafe wording had let 24 of 40 new unsafe texts through.
  Safety cases are no longer dispatched at all, and text that is not English is escalated.
- A worker whose lease ran out can no longer execute. If the operation already ran and only the answer was lost, that is recorded instead of failing or running twice.
- `deactivate-user` blocks a person at once, including open approvals. The session cookie is marked `Secure` behind a TLS proxy too.
- Load test with the real server. Engine 2.3.0, policy 1.3.0. Results of 2.2.0 kept in `evaluation/results/engine_2.2.0`.

## 1.2.0, 2026-12-22

- Security fix: some requests to defeat a protection could be approved by the safety reviewer (H3-45, H3-47 of the final test), others after a correction of the
  category. The block now covers more wording, stays through corrections, is checked again at approval and restart, and is enforced by a database trigger (migration 0003).
- Naming a part of the tagged machine no longer counts as a contradiction. Two more tickets get a quote.
- Protocol for an independent test, reviewer checklist and a tool for blind relabelling.
- Analysis of false safety escalations and of coverage. Thresholds unchanged. Original results kept and hashed.
- Engine 2.2.0, policy 1.2.0.

## 1.1.0, 2026-12-22

- New interface: side navigation, overview tiles that filter the list, progress per incident, light and dark theme. The open page updates itself.
- Online demo as a static website, built and published by its own workflow.
- Outages can be simulated from the dashboard, where demo faults are allowed.
- Trusted Types, same-origin resource policy, more browser features switched off.
- Workflow lint in CI, seven days of waiting time before dependency updates, private vulnerability reporting.

## 1.0.0, 2026-12-22

- Every incident needs a human decision. The starter sent routine tickets to dispatch on its own.
- Personal accounts with five roles replace two shared keys.
- Local embeddings, trained classifier, hybrid search and verbatim quotes replace keyword matching. The starter's engine stays as a baseline.
- 17 versioned, hash-checked documents replace ten manual sections.
- Durable worker with leases, backoff, dead letter and redrive. Hash-chained audit, backup, restore, retention, migrations.
- New dashboard, n8n workflow, containers, CI.
- Engine 2.1.1: exposed live parts count as a hazard. Found by the final test, see `docs/EVALUATION.md`.

Data from a starter database is not carried over. The service refuses such a file and leaves it alone.

## 0.1.0

The starter, imported unchanged in the first commit. Its own files are in `docs/baseline`.
