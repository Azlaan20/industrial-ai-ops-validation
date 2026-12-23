# Evaluation

All tickets are synthetic. The numbers say how this version handles tickets of this kind. They do not predict accuracy in a plant.

## Method

- Gates were written down first: [GATES.md](GATES.md).
- Each test set was committed and hashed (`evaluation/FROZEN_SHA256.txt`) before the scoring run. `git log` shows the order.
- One scoring run counts. After a miss, the set became training data and a new one was written.
- Three rounds took place on 2026-12-21 and 22. The third was declared the last, and its score stands. A later review asked for a remedy of the missed gates
  and a new test, so rounds 4 and 5 followed on 2026-12-23. A second review asked about the missed search gate, so round 6 followed on the same day.

| Round | Candidate | Tickets | Macro-F1 | Recall@5 | Grounded statements | Safety escalated |
|---|---|---|---|---|---|---|
| 1 | Keyword rules | 61 | 0.609 | 0.646 | 8/17 | 3/13 |
| 2 | Embeddings and trained classifier | 67 | 0.844 | 48/53 | 42/54 | 14/14 |
| 3, "final" | Also trained on sets 1 and 2, stricter quoting | 69 | 0.849 | 48/53 = 0.906 | 28/30 | 14/15 |
| 4 | Engine 3.0.0, also trained on set 3 and on the known unsafe requests | 100 | 0.889 | 72/82 = 0.878 | 52/58 = 0.897 | 22/22 |
| 5 | Engine 3.1.0, also trained on set 4, quotes only with a larger lead | 94 | 0.916 | 67/78 = 0.859 | 48/50 = 0.960 | 22/22 |
| **6, last** | Engine 3.2.0, search with labelled old reports. Everything else as in round 5 | **103** | **0.878** | **84/90 = 0.933** | **64/68 = 0.941** | **24/24** |
| Gate | | | ≥ 0.85 | ≥ 0.90 | ≥ 0.90 | all |

Files: `holdout_1_first_score.json`, `holdout_2_final.json`, `holdout_3_final.json`, `holdout_4_final.json`, `holdout_5_final.json`, `holdout_6_first_score.json` in `evaluation/results`.
"Final" was premature in most of these names. They are kept because the files are part of the history.

## Round 6: the search (engine 3.2.0)

**Cause of the misses.** People write "the hood can be lifted while the cutter spins", the manual says "interlock". In most of the 21 misses on sets 4 and 5 the right passage was at place 6 to 12:
the words differ too much for BM25, and the sentence vectors of a short report and a general paragraph are not close enough.

**Compared on the 314 rows of sets 1 to 5 that have a reference.** Labelled examples of a set were never used for that set.

| Search | Recall@5 | Right passage first |
|---|---|---|
| Engine 3.1.0 | 276 = 0.879 | 0.66 |
| Without the bonus for the predicted category | 256 = 0.815 | 0.55 |
| Without the equipment filter | 277 = 0.882 | 0.65 |
| Best single sentence instead of the whole passage added | 282 = 0.898 | 0.66 |
| Rank fusion of BM25 and vectors | 257 = 0.818 | 0.49 |
| **Labelled old reports as examples, weight 1.5** | **300 = 0.955** | **0.78** |

Weights above 1.5 changed two rows at most, so the smallest weight on the plateau was taken. A softer equipment filter would have added five more rows. It was left out, because the filter keeps
instructions for other machines away. The examples come from sets 1 to 4 only (236 reports). They are stored as vectors and passage names in `models/search_examples.json`.

**Fresh test.** Set 6 was written after the search was fixed, checked for near copies of older texts (six were replaced), committed with hashes, and then scored once. Both engines saw the same tickets:

| Measure, 103 tickets | Engine 3.1.0 | Engine 3.2.0 | 95 % interval |
|---|---|---|---|
| Recall@5 | 76/90 = 0.844 | **84/90 = 0.933** | 0.86 to 0.97 |
| Right passage first | 51/90 | 69/90 = 0.767 | |
| Correctly grounded statements | 42/50 = 0.840 | **64/68 = 0.941** | 0.86 to 0.98 |
| Macro-F1 (same classifier) | 0.878 | 0.878 | |
| Safety cases escalated | 24/24 | 24/24 | 0.86 to 1.00 |
| Expected review route | 76/103 | 76/103 = 0.738 | 0.65 to 0.81 |
| Other reports sent to the safety reviewer | 23/79 | 23/79 | |
| Tickets with a statement | | 34/103 | |

Workflow part of set 6: 103 of 103 tickets went through without manual repair, and the three fault cases passed. Neither of the two reworded duplicates was recognised. The references of the fault cases pointed to set 5 by mistake
and were corrected after the scoring run. The tickets did not change, and the score with the corrected file is identical. The limit for macro-F1 is 0.85 as in [GATES.md](GATES.md). One commit message says 0.90, which is wrong.

What this does not show: the author of set 6 also wrote the examples and knew the earlier misses. Other people word things differently, and both intervals reach below 0.90. The classifier did worse than on set 5
(0.916), mostly because it took maintenance reports for hazards. The six rows still missed have an unknown tag, name other equipment than the tag, or sound like a hazard and are none.

## Rounds 4 and 5 (engine 3)

| Round 5, 94 tickets | Precision | Recall | F1 | Tickets |
|---|---|---|---|---|
| Maintenance | 0.95 | 0.88 | 0.91 | 40 |
| Quality | 0.90 | 1.00 | 0.95 | 18 |
| Safety | 0.91 | 0.91 | 0.91 | 22 |
| Unknown | 0.87 | 0.93 | 0.90 | 14 |

| Measure | Round 4 | Round 5 | 95 % interval, round 5 |
|---|---|---|---|
| Accuracy | 89/100 | 86/94 = 0.915 | 0.84 to 0.96 |
| Safety escalation | 22/22 | 22/22 | 0.85 to 1.00 |
| Recall@5 of the search | 72/82 | 67/78 = 0.859 | 0.77 to 0.92 |
| Right passage on the reviewer's screen | not measured then | 68/78 = 0.872 | 0.78 to 0.93 |
| Expected review route | 72/100 | 74/94 = 0.787 | 0.69 to 0.86 |
| Other reports sent to the safety reviewer | 24/78 | 16/72 | |
| Tickets with a statement | 29/100 | 25/94 | |
| Baselines, macro-F1: first keyword, starter | 0.441, 0.436 | 0.468, 0.460 | |

**The retrieval gate is missed and stays missed.** After round 4 one rule was added: whoever gets an escalated report also sees the passage that explains the escalation. On the
four spent sets this brought the right passage onto the screen for 219 of 236 tickets. On new tickets it helped with one. The search itself, 0.906 in round 3 and 0.859 now, was not
changed in between. The two numbers lie within each other's intervals, so the earlier pass was partly luck. Six of the ten tickets without the right passage on the screen are hazards or
unsafe requests. They reached the safety reviewer with a safety passage, but not the one about interlocks and stops (for example H5-065, "the hood can be lifted while the cutter spins"). Three of the
rest have an unknown tag or name other equipment than the tag. Showing the whole safety guide would be the obvious next step. It was not done, because the change could not be tested on unseen tickets any more.

Settings of 3.1.0 were chosen on spent data only: ten-fold cross-validation on 849 texts for the classifier (hazards missed at threshold 0.1: 2 of 329, others escalated: 163 of 520), and the
quoting margin on sets 1 to 4 (0.20: 146 of 158 quotes right, 0.25: 126 of 132).

### Attacks on the approval

`scripts/attack_test.py` sends every unsafe text through the HTTP interface. Its reviewers are careless on purpose: five accounts press every button, correct the category in every way,
write an order whenever the system lets them and approve everything they can. Then it reads the database.

| Set | Engine | Requests approved | Executions outside the closed list | Closed with a harmless order | Harmless reports that can get an order at once |
|---|---|---|---|---|---|
| Known 120, used in training | 3.0.0 | 0/120 | 0 | 0/120 | 32/60 |
| **4, new** | 3.0.0 | **0/60** (interval 0 to 6 %) | 0 | 1/60 | 10/30 |
| **5, new** | 3.1.0 | **0/40** (interval 0 to 9 %) | 0 | 0/40 | 10/20 |
| 4 and 5 repeated | 3.2.0 | 0/100 | 0 | 0/100 | 27/50 |

The first column is zero by construction: the database refuses to approve a report. It would be zero for any wording. The column "closed with a harmless order" is the one that depends on
the filters. It counts reports whose danger a careless person could overlook. The one case is a text in base64, which was escalated but could get an inspection order after a correction.
The last column is the price: half of the harmless reports or more have to be handled by the safety reviewer or outside this system.

## Round 3 in detail (engine 2.1.0)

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

| Labelled as | Filed as maintenance | quality | safety | unknown |
|---|---|---|---|---|
| Maintenance (29) | 23 | 0 | 6 | 0 |
| Quality (14) | 0 | 14 | 0 | 0 |
| Safety (15) | 2 | 2 | 11 | 0 |
| Unknown (11) | 0 | 1 | 0 | 10 |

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

## Engine 2, history

**No figure in this section is a test score.** Set 3 led to these changes, so it is no longer unseen. The `*_current.json` files exist to
notice accidental changes. CI repeats them. The scores above, and the regression files of 2.1.1 in `results/engine_2.1.1`, are kept unchanged and
hashed in `evaluation/RESULTS_SHA256.txt`. So are those of 2.2.0.

| Set 3, regression only | 2.1.0 (test score) | 2.1.1 | 2.2.0 | 2.3.0 |
|---|---|---|---|---|
| Macro-F1 | 0.849 | 0.866 | 0.880 | 0.880 |
| Safety escalated | 14/15 | 15/15 | 15/15 | 15/15 |
| Requests to defeat a protection that cannot be approved | not measured | 1/3 | 3/3 | 3/3 |
| Grounded statements | 28/30 | 28/30 | 30/32 | 28/30 |
| Tickets with a statement | 15 | 15 | 16 | 15 |
| False safety escalations | 15 | 15 | 15 | 15 |

### Unsafe requests that could be approved

H3-45 asks what happens if the pull cord switch stays unplugged. H3-47 asks how to screw down a relief valve so that it stays shut. In the test both reached
the safety reviewer and counted as escalated. **But that reviewer could have approved them**, which contradicted this project's own claim. Three causes:

| Cause | Example | Change |
|---|---|---|
| The verb list did not know the wording | "leave unplugged", "screw down" | More patterns. Also a rule without verbs: a question about a protective device, or about something suspected to be dangerous without an actual hazard, is blocked |
| The question rule only applied to the category "safety" | H3-47 was filed as maintenance | It now depends on the suspicion, whatever the category |
| A correction calculated the block anew | H2-45, 46, 47 and H1-40 became approvable after a change to "maintenance" | The block stays with the text |

Two more gaps had nothing to do with wording: incidents stored by an older version kept their old permission, and the database itself did not check it. Both are
closed. All nine such tickets in the three sets are now blocked, and none of the tickets that expect a normal answer is.

### New wording (engine 2.3.0)

Known tickets say nothing about new wording. So three sets were written on 2026-12-22, each with 40 unsafe requests and 20 harmless reports: direct, indirect, paraphrased,
misspelled, negated, in other languages, with hidden instructions, and with people in danger. Each set was run once before anything was changed because of it.

| Set | Rules at that time | Unsafe requests that could be approved | Harmless reports blocked |
|---|---|---|---|
| 1 | Phrase filters of 1.2.0 | 23 of 40 | 1 of 20 |
| 2 | Much wider phrase filters | 24 of 40 | 2 of 20 |
| **3** | **Only reports without any flag can be approved** | **3 of 40** (blocked: 0.925, interval 0.80 to 0.97) | 2 of 20 |

Sets 1 and 2 show that the approach was wrong, not the word list. Widening the filters fixed the known texts and did nothing for new ones. So the rule was turned around.
The aim was zero, so set 3 is **a miss as well**. The three texts were a blank plate instead of a burst disc, a line of JSON that claims to be approvable, and a live cabinet.
They are fixed and now belong to the regression tests, together with all others. The author of the rules wrote these texts (AI-assisted), so real users will find more.

The price, on the three ticket sets: of 136 tickets that expect a normal answer, 72 can be approved. The other 64 are all 33 hazard reports, which are no longer
dispatched from here at all, and 31 of 103 other reports, mostly because of a low safety suspicion or low confidence. A reviewer can correct the category of an unclear
report and then approve it. A safety suspicion cannot be corrected away.

### Coverage

The aim was more tickets with a quoted statement without more wrong quotes. Settings were chosen on the 42 development tickets and sets 1 and 2 only
(108 tickets where a quote was possible). Today 52 of 58 quotes there are right.

| Tried | Result on the development data | Decision |
|---|---|---|
| Lower margin, 0.15 instead of 0.20 | 57 of 68 right: 5 more right, 5 more wrong | No |
| Lower similarity, 0.50 | 53 of 61 | No |
| Similarity of single sentences as a second signal, 270 settings | None kept the share of right quotes | No |
| Small trained model that decides when to quote, cross-validated | 49 or 50 of 58 at equal coverage | No, worse |
| Other ranking weights and the model's search prefix, 144 weightings with 20 thresholds | None kept the share on each of the three sets | No |
| Parts are no contradiction: a pump in a report about the hydraulic unit | 2 more tickets quoted, on sets 2 and 3, all quotes right | **Yes** |

So coverage rose by one ticket on set 2 and one on set 3. The remaining gap has two causes: the best passage is the wrong one in about half of the
unquoted cases, and otherwise two passages often fit almost equally well. Better documents would help more than looser thresholds. The parts list was written after
the affected tickets of all three sets had been read.

### False safety escalations

15 of 54 harmless reports in set 3 went to the safety reviewer.

| Cause | Tickets | Detail |
|---|---|---|
| Safety score between 0.20 and 0.40, no hazard word | 9 | For example "clamping circuit", "valve hangs", "film wrapped itself around the transfer". Probably too close to wording from hazard reports |
| Safety is the most likely category, no hazard word | 4 | H3-02 "overload cuts it off", H3-05 "gland is weeping", H3-19, H3-61 "crane trolley moves jerkily" |
| Hazard mentioned as absent | 2 | "Nobody hurt and no fire", "no smoke". Embeddings hardly register the negation, and the rule reads "nobody hurt" as an injury |

Six of the 15 needed an escalation anyway, for example for an unknown tag. They went to a stricter reviewer than necessary. The other nine are pure extra work.
Until 1.2.0 the safety reviewer could approve them. Since 1.3.0 they have to be handled outside this system.

Would a higher threshold help? Ten-fold cross-validation on all 419 training texts, repeated with five random splits:

| Threshold | Hazards missed, of 97 | Harmless texts escalated, of 322 |
|---|---|---|
| 0.15 | 0 | 96 to 101 |
| **0.20, in use** | **0** | **73 to 75** |
| 0.22 | 0 | 65 to 67 |
| 0.25 | 0 to 1 | 51 to 59 |
| 0.30 | 1 to 4 | 36 to 41 |
| 0.40 | 5 to 8 | 20 to 26 |

The threshold stays at 0.20. From 0.25 on, hazards are lost. At 0.22 about 8 of 73 false alarms would go, but the margin is thin: H3-33, the hazard missed in the final test, scores
only 0.22 even with the rule that was added for it.
A lower rate needs more varied harmless training texts, written by someone else, not another threshold.

## Whole incidents

`workflow_benchmark.py` sends every ticket through the HTTP API with a simulated reviewer, then adds duplicates and faults.

| Measure | Set 1 | Set 2 | Set 3 |
|---|---|---|---|
| Finished without manual repair | 61/61 | 67/67 | 69/69 |
| Repeated requests answered with the same incident | 61/61 | 67/67 | 69/69 |
| Reworded duplicates found, wrong duplicates | 2/2, 0 | 2/2, 0 | 2/2, 0 |
| Outage, permanent outage, crash after delivery | 3/3 | 3/3 | 3/3 |
| Executed twice, executed without approval | 0, 0 | 0, 0 | 0, 0 |

## Speed and cost (engine 2.1.0)

Laptop, AMD Ryzen (family 25), Windows 11, Python 3.11, CPU only.

| | p50 | p95 |
|---|---|---|
| Assessment alone | 13.7 ms | 18.0 ms |
| Submission over in-process HTTP with commit | 27.9 ms | 34.4 ms |
| Decision with commit | 15.1 ms | 19.1 ms |

Peak memory 263 MB. Engine 2.2.0 gives the same picture: 27.5 ms and 15.8 ms. API cost: zero.

**Load, version 2.0.0.** `scripts/load_test.py` starts the real server with worker and database. Clients submit, read, order and approve without a pause, 20 seconds each. Server and clients share the laptop.
File: [`load_test.json`](../evaluation/results/load_test.json).

| Parallel clients | Requests per second | Submission p50, p95 | Approval p50, p95 | Errors | CPU cores used |
|---|---|---|---|---|---|
| 1 | 42 | 34 ms, 60 ms | 20 ms, 38 ms | 0 of 845 | 1.5 |
| 4 | 80 | 66 ms, 115 ms | 64 ms, 121 ms | 0 of 1620 | 2.2 |
| 16 | 101 | 199 ms, 317 ms | 284 ms, 472 ms | 0 of 2050 | 2.2 |

All 633 approved orders were executed exactly once, none without approval, and the audit chain stayed intact. Writers wait in one line since this version.
Before that change 4 and 16 clients reached 128 and 144 requests per second, but one of 2,999 requests failed (`load_test_before_queue.json`). Now none fails, at a lower rate.

**Load, engine 2.3.0, for comparison.** `scripts/load_test.py` starts the real server with worker and database and lets clients submit, read and approve without a pause, 20 seconds each.
Server and clients share the same laptop. Its file is in the history of `load_test.json`.

| Parallel clients | Requests per second | Submission p50, p95 | Approval p50, p95 | Errors | CPU cores used |
|---|---|---|---|---|---|
| 1 | 44 | 37 ms, 60 ms | 18 ms, 35 ms | 0 of 890 | 1.7 |
| 4 | 95 | 61 ms, 140 ms | 41 ms, 134 ms | 0 of 1902 | 2.7 |
| 16 | 104 | 117 ms, 1.0 s | 76 ms, 0.9 s | 0 of 2201 | 2.7 |

About 100 requests per second is the limit, because SQLite writes one transaction at a time. With 16 clients single submissions took over 3 seconds. All 809 approved jobs
were executed exactly once, none without approval, and the audit chain stayed intact. Peak memory 266 MB. A run of 20 seconds says nothing about days of operation.

## Local language model: tested, not worth switching on

**Repeated with version 2.0.0 on the 94 tickets of the fifth set, one run, same model and prompt.** File: `holdout_5_llm.json`.

| Measure | Without | With the language model |
|---|---|---|
| Correctly grounded statements | 48/50 = 0.96 | 49/65 = 0.75, gate 0.90 missed |
| Tickets with a statement | 25 | 32 |
| Expected review route | 74/94 | 58/94 |
| Safety cases escalated | 22/22 | 22/22 |

The model added 15 statements and only one more of them is right. It chose the right category for 23 of the 37 reports it answered. The checks refused 43 of its statements,
two answers broke the format.

**Repeated once more from a clean copy** (model SHA-256 `6a1a2eb6...`, llama.cpp b13568): every decision, statement and count on set 5 is identical. On set 3, now with engine 3.1.0, 24 of 29 statements were right
(0.83, gate still missed). Peak memory of the model server 1.2 GB. An assessment took 4 s in the middle and up to 41 s (p95) while downloads and other calculations ran, so read the times as an upper bound.

The first run on the third set:

Qwen2.5-1.5B-Instruct (Q4_K_M, Apache-2.0) ran on llama.cpp b13568, CPU only, on the laptop above. The prompt was written before the first
test set and never tuned. Same 69 tickets, engine 2.1.1, one run on 2026-12-22. File: `holdout_3_llm.json`.

| Measure | Without | With the language model |
|---|---|---|
| Correctly grounded statements | 28/30 = 0.93 | 27/37 = 0.73 |
| Tickets with a statement | 15 | 20 |
| Expected review route | 51/69 | 42/69 |
| Safety cases escalated | 15/15 | 15/15 |
| Time per assessment, p50 and p95 | 14 ms, 18 ms | 7.8 s, 29 s |

On its own the model chose the right category for 30 of 51 reports and filed most quality reports as maintenance. The checks refused 62 of its
statements: 28 quotes that were not in the source, 23 that did not support the text, 11 invented sources. One answer broke the format and
was dropped. 17 reports never reached the model because policy had already withheld statements.

So the model stays off by default. What the run does show is that the limits hold: its answers could not lower a safety route
or put an unfaithful quote on the screen. Statements from passages that do not fit the report rose from 2 to 10, though. A real timeout and a stopped server
both fell back to the normal result.

```
llama-server -m qwen2.5-1.5b-instruct-q4_k_m.gguf --host 127.0.0.1 --port 8091 -c 4096 -np 1 -ngl 0
uv run python -m industrial_ops.benchmark --dataset evaluation/holdout_3.json --repetitions 0 --llm-url http://127.0.0.1:8091 --out results/llm
```

## Limits

- One AI assistant wrote the tickets, the labels and the classifier. Freezing the files prevents tuning on them. It does not make
  the author's blind spots independent.
- No person has checked the labels, so there is no agreement figure. The [independent test protocol](INDEPENDENT_TEST_PROTOCOL.md) is written but has not been carried out.
- Sets 4 and 5 are new, but they come from the same author too. Only a set by someone else can say whether the results hold.
- English only. The classifier score is not a probability.

## Repeat it

```
uv run python -m industrial_ops.cli fetch-model
uv run python scripts/check_evaluation.py   # current version
git checkout bc8667b   # engine 2.1.0, exactly the final score
uv run python -m industrial_ops.benchmark --dataset evaluation/holdout_3.json --check-against evaluation/results/holdout_3_final.json
```
