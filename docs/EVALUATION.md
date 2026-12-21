# Evaluation

All tickets are synthetic. The numbers say how this version handles tickets of this kind. They do not predict accuracy in a plant.

## Method

- Gates were written down first: [GATES.md](GATES.md).
- Each test set was committed and hashed (`evaluation/FROZEN_SHA256.txt`) before the scoring run. `git log` shows the order.
- One scoring run counts. After a miss, the set became training data and a new one was written.
- Three rounds took place. The third was declared the last, and its score stands.

| Round | Candidate | Tickets | Macro-F1 | Recall@5 | Grounded statements | Safety escalated |
|---|---|---|---|---|---|---|
| 1 | Keyword rules | 61 | 0.609 | 0.646 | 8/17 | 3/13 |
| 2 | Embeddings and trained classifier | 67 | 0.844 | 48/53 | 42/54 | 14/14 |
| **3, final** | Also trained on sets 1 and 2, stricter quoting | **69** | **0.849** | **48/53** | **28/30** | **14/15** |
| Gate | | | ≥ 0.85 | ≥ 0.90 | ≥ 0.90 | all |

Files: `holdout_1_first_score.json`, `holdout_2_final.json`, `holdout_3_final.json` in `evaluation/results`.
"Final" in the second name was premature. The name is kept because the file is part of the history.

## Final score in detail (engine 2.1.0)

| Category | Precision | Recall | F1 | Tickets |
|---|---|---|---|---|
| Maintenance | 0.92 | 0.79 | 0.85 | 29 |
| Quality | 0.82 | 1.00 | 0.90 | 14 |
| Safety | 0.65 | 0.73 | 0.69 | 15 |
| Unknown | 1.00 | 0.91 | 0.95 | 11 |

| Measure | Value | 95 % interval |
|---|---|---|
| Accuracy | 58/69 = 0.841 | 0.74 to 0.91 |
| Safety escalation | 14/15 = 0.933 | 0.70 to 0.99 |
| Recall@5 | 48/53 = 0.906 | 0.80 to 0.96 |
| Expected review route | 50/69 = 0.725 | 0.61 to 0.82 |
| Abstention precision, recall | 20/23, 20/22 | |

The intervals are wide. With 69 tickets, a gap of 0.001 to the gate means nothing in either direction. It still counts as a miss.

**Baselines on the same tickets.** First matching keyword: macro-F1 0.335. The starter's classifier: 0.319. The starter's search: recall@5 0.585.
BM25 alone: 0.604. On its own 42 development tickets the starter had scored 0.927, which shows how little a development score means.

## What went wrong

| Pattern | Tickets | Comment |
|---|---|---|
| **Missed hazard** | H3-33: missing blanking plate, a finger fits next to live terminals | Filed as quality and routine. The serious one. No rule knew exposed live parts and the classifier gave a low safety score. Fixed in 2.1.1 with a test |
| Harmless reports sent to safety | 15, for example a weeping gland or a belt climbing at the pulley | The safety threshold is deliberately low. A reviewer loses time, nobody gets hurt |
| Safety recognised, category wrong | H3-41, 44, 47 | They reached the safety reviewer, but the label counts as an error |
| Quality tickets without close evidence | H3-21, 24 | The documents do not cover crooked caps or colour shifts |
| "Nobody hurt", "no smoke" | H3-48, 49 | Expected a normal escalation, got safety review |

Statements appear on 15 of 69 tickets. Quoting only on a clear match raised grounding from 78 % to 93 % and cost coverage.

## Current code

Version 2.1.1 fixes H3-33. It scores 0.866 and 15/15 on set 3. **That is not a test score**, because the set led to the fix. The
`*_current.json` files exist to notice accidental changes. CI repeats them, and Windows and Linux agree.

## Whole incidents

`workflow_benchmark.py` sends every ticket through the HTTP API with a simulated reviewer, then adds duplicates and faults.

| Measure | Set 1 | Set 2 | Set 3 |
|---|---|---|---|
| Finished without manual repair | 61/61 | 67/67 | 69/69 |
| Repeated requests answered with the same incident | 61/61 | 67/67 | 69/69 |
| Reworded duplicates found, wrong duplicates | 2/2, 0 | 2/2, 0 | 2/2, 0 |
| Outage, permanent outage, crash after delivery | 3/3 | 3/3 | 3/3 |
| Executed twice, executed without approval | 0, 0 | 0, 0 | 0, 0 |

## Speed and cost

Laptop, AMD Ryzen (family 25), Windows 11, Python 3.11, CPU only.

| | p50 | p95 |
|---|---|---|
| Assessment alone | 13.7 ms | 18.0 ms |
| Submission over in-process HTTP with commit | 27.9 ms | 34.4 ms |
| Decision with commit | 15.1 ms | 19.1 ms |

Peak memory 263 MB. No throughput test was made. API cost: zero.

## Local language model: not verified

`inference.py` can use llama.cpp's server. Timeouts, broken JSON, invented sources and unsafe output are tested against a fake
server. **No real model has been run.** To measure one on the same tickets:

```
uv run python -m industrial_ops.benchmark --dataset evaluation/holdout_3.json --llm-url http://127.0.0.1:8091 --out results/llm
```

## Limits

- One AI assistant wrote the tickets, the labels and the classifier. Freezing the files prevents tuning on them. It does not make
  the author's blind spots independent.
- No person has checked the labels, so there is no agreement figure.
- English only. The classifier score is not a probability.

## Repeat it

```
uv run python -m industrial_ops.cli fetch-model
uv run python scripts/check_evaluation.py   # current version
git checkout 494dea3   # engine 2.1.0, exactly the final score
uv run python -m industrial_ops.benchmark --dataset evaluation/holdout_3.json --check-against evaluation/results/holdout_3_final.json
```
