# Industrial AI Operations and Validation

[![CI](https://github.com/Azlaan20/industrial-ai-ops-validation/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Azlaan20/industrial-ai-ops-validation/actions/workflows/ci.yml)
[![CodeQL](https://github.com/Azlaan20/industrial-ai-ops-validation/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/Azlaan20/industrial-ai-ops-validation/actions/workflows/codeql.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-0b5f74)](LICENSE)

**[Open the online demo](https://azlaan20.github.io/industrial-ai-ops-validation/)**, no installation or account needed.

Someone on a shop floor reports a problem. This system sorts the report, finds the document passages that apply, quotes
them, and routes it to a person. Nothing moves until that person decides. Approved work goes to a **simulated**
dispatcher with retries, dead letters and a tamper-evident audit trail.

![Incident with cited passages and decision buttons](docs/images/incident-detail.png)

> **Scope.** A local demonstration on synthetic data. It connects to no plant, sends no messages and must not be used for
> safety decisions. Two of its own accuracy gates were missed, see below.

## Try it online

The [demo](https://azlaan20.github.io/industrial-ai-ops-validation/) runs entirely in your browser. Pick a role and approve a report, try to approve a
request to bypass a light curtain, tamper with the audit log, or simulate an outage. Its assessments were calculated beforehand by the
real engine and CI checks that they still match. Review, retries and the audit chain are re-implemented in [demo.js](demo/demo.js), so for the
real service, your own texts and the API, install it.

## Run it

You need [uv](https://docs.astral.sh/uv/getting-started/installation/). It brings its own Python.

```
git clone https://github.com/Azlaan20/industrial-ai-ops-validation
cd industrial-ai-ops-validation
uv run python -m industrial_ops.cli demo
```

The first start downloads an embedding model (134 MB, pinned and hash-checked), creates local users and adds ten example
reports. Open <http://127.0.0.1:8000> and sign in with a user from `.local/credentials.json`. No account, key or paid
service is involved. Without the download: add `--rules-only`. Port 8000 in use: add `--port 8010`.

With containers: `docker compose --profile n8n up --build` also starts n8n. See [deployment](docs/DEPLOYMENT.md).

## What it does

| Step | How |
|---|---|
| Intake | Dashboard, HTTP API or n8n webhook. Strict schema, idempotency keys, near-duplicate detection |
| Assessment | Local sentence embeddings with a small trained classifier, plus explicit hazard rules |
| Evidence | Hybrid keyword and semantic search over 17 versioned documents. Statements are verbatim quotes with a source |
| Policy | Deterministic. Unclear, unsupported or hostile input is escalated. A recognised request to defeat a protection cannot be approved by any role, not even after a correction |
| Decision | Approve, reject or correct, always with a reason. Nobody decides on their own report. Safety cases need a safety reviewer |
| Dispatch | Mock only. Leases, backoff with jitter, dead letter, redrive, at most one execution per approval |
| Audit | Append-only, hash-chained, verifiable from the dashboard or the command line |

A local language model can be attached. It is off by default because [the one tested made results worse](docs/EVALUATION.md#local-language-model-tested-not-worth-switching-on):
grounding fell from 0.93 to 0.73 and an assessment took 8 seconds instead of 14 ms. The safety routing held.

## Results

Final test set: 69 tickets, frozen in Git before the single scoring run. Gates were declared before any test set existed.

| Measure | Result | Gate | |
|---|---|---|---|
| Classification macro-F1 | 0.849 (keyword baseline 0.335) | ≥ 0.85 | **missed** |
| Safety cases escalated | 14 of 15 | all | **missed** |
| Retrieval recall@5 | 48 of 53 = 0.906 (starter 0.585) | ≥ 0.90 | met |
| Correctly grounded statements | 28 of 30 = 0.933 | ≥ 0.90 | met |
| Double or unapproved simulated executions | 0 | 0 | met |

The missed safety case is fixed and has a test, but the score stays as it was: a set that led to a fix is no longer unseen.
The price of caution is visible too: 15 of 54 harmless reports went to safety review, and only 15 of 69 tickets got a quoted
statement. The tickets and labels were written by the same AI assistant as the classifier, so expect lower numbers on
real reports. Full method, earlier misses and every error: [evaluation](docs/EVALUATION.md).

Version 1.2.0 closed a gap found in that error analysis: two of three requests to defeat a protection had been sent to the safety reviewer,
but the approve button was not locked. All nine such tickets in the three sets are now blocked for every role. That is a repair on known tickets, not
evidence about new wording. **No independent person has tested or reviewed this yet.** The [test protocol](docs/INDEPENDENT_TEST_PROTOCOL.md)
and the [reviewer checklist](docs/REVIEWER_CHECKLIST.md) are ready for someone who wants to.

On the test laptop an assessment takes 14 ms (median) and a whole submission 28 ms. Peak memory is 263 MB. Cost is zero.

## Tested

312 unit and integration tests, 18 browser tests in Chromium, and [nine recorded scenarios on a real n8n 2.49.9](docs/N8N.md). Branch coverage is
83 % or more in every critical module. Details: [testing](docs/TESTING.md), [requirement status](docs/STATUS.md).

## Read more

[Architecture](docs/ARCHITECTURE.md) · [Security](SECURITY.md) · [Evaluation](docs/EVALUATION.md) · [Dataset](docs/DATASET.md) ·
[Independent test](docs/INDEPENDENT_TEST_PROTOCOL.md) · [Reviewer checklist](docs/REVIEWER_CHECKLIST.md) ·
[n8n](docs/N8N.md) · [Deployment](docs/DEPLOYMENT.md) · [Runbook](docs/RUNBOOK.md) · [Three-minute walkthrough](docs/WALKTHROUGH.md) ·
[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

## Who made this

A project by Azlaan Ranjha. Code: [MIT](LICENSE).
