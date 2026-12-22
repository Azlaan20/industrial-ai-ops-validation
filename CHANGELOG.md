# Changelog

## 1.0.0, unreleased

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
