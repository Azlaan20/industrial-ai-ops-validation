# Changelog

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
