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
| Policy | Deterministic. Unclear, unsupported or hostile input is escalated. Only a report without any flag can be approved. Safety cases never can, by no role and after no correction |
| Decision | Approve, reject or correct, always with a reason. Nobody decides on their own report. Safety cases need a safety reviewer |
| Dispatch | Mock only. Leases, backoff with jitter, dead letter, redrive, at most one execution per approval. Every approval is checked again before dispatch |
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

Requests to defeat a protection were the hardest part. Version 1.2.0 locked the approve button for the known cases. For 1.3.0, three sets of 40 newly worded unsafe
requests were written. Looking for unsafe phrases let 23 and 24 of 40 through. Since then only reports without any flag can be approved, and on the third, untouched set
3 of 40 got through (interval 80 to 97 % blocked). Those three are fixed, but **expect that new wording can still get past the rules**. The price: 64 of 136 answerable reports of the test sets,
including all 33 hazard reports, can no longer be approved here. All of it was written by the same author.
**No independent person has tested or reviewed this yet.** The [test protocol](docs/INDEPENDENT_TEST_PROTOCOL.md)
and the [reviewer checklist](docs/REVIEWER_CHECKLIST.md) are ready for someone who wants to.

On the test laptop an assessment takes 14 ms (median) and a whole submission 28 ms. Under load the server handled about 100 requests per second without an error, with clearly longer waits from 16 parallel clients on.
Peak memory is 266 MB. Cost is zero.

## Tested

348 unit and integration tests, 18 browser tests in Chromium, and [nine recorded scenarios on a real n8n 2.49.9](docs/N8N.md). Branch coverage is
83 % or more in every critical module. Details: [testing](docs/TESTING.md), [requirement status](docs/STATUS.md).

## Read more

[Architecture](docs/ARCHITECTURE.md) · [Security](SECURITY.md) · [Evaluation](docs/EVALUATION.md) · [Dataset](docs/DATASET.md) ·
[Independent test](docs/INDEPENDENT_TEST_PROTOCOL.md) · [Reviewer checklist](docs/REVIEWER_CHECKLIST.md) ·
[n8n](docs/N8N.md) · [Deployment](docs/DEPLOYMENT.md) · [Runbook](docs/RUNBOOK.md) · [Three-minute walkthrough](docs/WALKTHROUGH.md) ·
[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

## Who made this

A project by Azlaan Ranjha. Code: [MIT](LICENSE).
