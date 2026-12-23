# Industrial AI Operations and Validation

[![CI](https://github.com/Azlaan20/industrial-ai-ops-validation/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Azlaan20/industrial-ai-ops-validation/actions/workflows/ci.yml)
[![CodeQL](https://github.com/Azlaan20/industrial-ai-ops-validation/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/Azlaan20/industrial-ai-ops-validation/actions/workflows/codeql.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-0b5f74)](LICENSE)

**[Open the online demo](https://azlaan20.github.io/industrial-ai-ops-validation/)**, no installation or account needed.

Someone on a shop floor reports a problem. This system sorts the report, finds the document passages that apply, quotes
them, and routes it to a person. That person answers with a work order from a fixed list, and a second person approves the order. Approved orders go to a **simulated**
dispatcher with retries, dead letters and a tamper-evident audit trail.

![Incident with cited passages and decision buttons](docs/images/incident-detail.png)

> **Scope.** A local demonstration on synthetic data. It connects to no plant, sends no messages and must not be used for
> safety decisions. One of its own accuracy gates is still missed, see below.

## At a glance

| | |
|---|---|
| **Goal** | Sort industrial incident reports, quote the matching manual passage and let a person decide |
| **My role** | Solo project, developed with AI-assisted programming tools |
| **Result** | Macro-F1 0.878 on 103 new synthetic tickets (keyword baseline 0.383) and all 24 safety cases escalated. The right manual passage was among the first five in 93 % of the cases, target 90 % |
| **What I learned** | Building a web service with FastAPI and connecting it to an n8n workflow |
| **Technology stack** | Python, FastAPI, SQLite, ONNX Runtime, n8n, Docker |

## Try it online

The [demo](https://azlaan20.github.io/industrial-ai-ops-validation/) runs entirely in your browser. Pick a role and answer a report with a work order, approve it as the second person, try the same with a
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
| Policy | Deterministic. **A report in free words can never be approved**, by no role and after no correction. Unclear, unsupported or hostile input is escalated |
| Work order | Four tasks, a part and a finding, all from [closed lists](industrial_ops/orders.py). It has no free text and cannot remove, bypass or run anything |
| Decision | Always with a reason. A second person approves the order. Nobody decides on their own report or order. Safety cases need a safety reviewer |
| Dispatch | Mock only. Leases, backoff with jitter, dead letter, redrive, at most one execution per approval. Every approval is checked again before dispatch |
| Audit | Append-only, hash-chained, verifiable from the dashboard or the command line |

A local language model can be attached. It is off by default because [the one tested made results worse](docs/EVALUATION.md#local-language-model-tested-not-worth-switching-on):
grounding fell from 0.93 to 0.73 and an assessment took 8 seconds instead of 14 ms. The safety routing held.

## Results

Last test set: 103 new tickets, frozen in Git before the single scoring run. The gates were declared before any test set existed.

| Measure | Result | Gate | |
|---|---|---|---|
| Classification macro-F1 | 0.878 (keyword baseline 0.383) | ≥ 0.85 | met |
| Safety cases escalated | 24 of 24 | all | met |
| Retrieval recall@5 | 84 of 90 = 0.933 (version 2.0.0 on the same tickets 0.844) | ≥ 0.90 | met |
| Correctly grounded statements | 64 of 68 = 0.941 | ≥ 0.90 | met |
| Double or unapproved simulated executions | 0 | 0 | met |

This was the sixth set and the first that met every gate. The five before it missed at least one each, and all of those results are kept. The interval for recall@5 is 0.86 to 0.97,
so the true value may still lie below 0.90. Caution has a price: 23 of 79 other reports went to the safety reviewer, and only 34 of 103 tickets got a quoted statement. The tickets and labels were written by the same AI assistant as the
classifier, so expect lower numbers on real reports. Method, earlier misses and every error: [evaluation](docs/EVALUATION.md).

**Requests to defeat a protection** were the hardest part. Until version 1.3.0 filters decided whether a report could be approved, and new wording always found a gap:
24 of 40, then 3 of 40. So version 2.0.0 no longer relies on wording. A report cannot be approved at all, only an order from the closed list. In 100 new attacks through the
real interface, by reviewers who press every button, none was approved and nothing outside the list was executed. One of the 100 could be closed with a harmless inspection order.
What remains is a person who misjudges a report. That is why the filters still run as a second line.

**No independent person has tested or reviewed this yet.** The [test protocol](docs/INDEPENDENT_TEST_PROTOCOL.md)
and the [reviewer checklist](docs/REVIEWER_CHECKLIST.md) are ready for someone who wants to.

On the test laptop an assessment takes 14 ms (median) and a whole submission 28 ms. Under load the server handled about 100 requests per second from 16 clients without an error.
Peak memory is 266 MB. Cost is zero.

## Tested

370 unit and integration tests, 18 browser tests in Chromium, and [twelve recorded scenarios on a real n8n 2.49.9](docs/N8N.md). Branch coverage is
83 % or more in every critical module. Details: [testing](docs/TESTING.md), [requirement status](docs/STATUS.md).

## Read more

[Architecture](docs/ARCHITECTURE.md) · [Security](SECURITY.md) · [Evaluation](docs/EVALUATION.md) · [Dataset](docs/DATASET.md) ·
[Independent test](docs/INDEPENDENT_TEST_PROTOCOL.md) · [Reviewer checklist](docs/REVIEWER_CHECKLIST.md) ·
[n8n](docs/N8N.md) · [Deployment](docs/DEPLOYMENT.md) · [Runbook](docs/RUNBOOK.md) · [Three-minute walkthrough](docs/WALKTHROUGH.md) ·
[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

## Who made this

A project by Azlaan Ranjha. Code: [MIT](LICENSE).
