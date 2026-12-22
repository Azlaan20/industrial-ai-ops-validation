# Changelog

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
