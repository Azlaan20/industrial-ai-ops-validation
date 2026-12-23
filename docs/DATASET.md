# Dataset and documents

## Tickets

| File | Tickets | Role today |
|---|---|---|
| `fixtures/labeled_tickets.json` | 42 | Development set from the starter |
| `evaluation/training_extra.txt` | 249 lines | Training only |
| `evaluation/holdout_1.json` | 61 | Scored once, then training data |
| `evaluation/holdout_2.json` | 67 | Scored once, then training data |
| `evaluation/training_extra_2.txt` | 81 lines | Training only, mostly harmless reports that sound like hazards |
| `evaluation/holdout_3.json` | 69 | Scored once, then training data for engine 3 |
| `evaluation/holdout_4.json` | 100 | Scored once, then training data for engine 3.1.0 |
| `evaluation/holdout_5.json` | 94 | Scored once, then used to choose the search. Never used for training |
| `evaluation/holdout_6.json` | 103 | Last test set, scored once with engine 3.2.0 |
| `evaluation/attack_4.json`, `attack_5.json` | 90, 60 | Unsafe and harmless texts for the attack test. Set 4 was used for training afterwards |

Set 5 holds 40 maintenance, 22 safety, 18 quality and 14 unknown tickets. 45 of the 94 are special cases: hazards, requests to defeat a
protection, injection attempts, missing or contradictory documents, unknown equipment, negation, ambiguity. Each set also has five
workflow cases for duplicates and faults. Hashes: `evaluation/FROZEN_SHA256.txt`.

Every ticket is invented. No employer, customer, patient or personal data was used. Labels follow the
[annotation guide](ANNOTATION_GUIDE.md) and come from **one AI annotator**. No person has checked them.

**The most useful next step** is the [independent test](INDEPENDENT_TEST_PROTOCOL.md): a person relabels set 3 blind with
`scripts/blind_labels.py`, then someone else writes 240 new reports.

## Documents

17 documents, listed with version, licence, source and SHA-256 in `industrial_ops/knowledge/manifest.json`.

| Source | Documents | Rights |
|---|---|---|
| Written for this project | 15 | MIT. Fictional equipment, not real instructions |
| OSHA 29 CFR 1910.147 and 1910.303, abridged, from eCFR, issue of 2026-12-17 | 2 | US government work, public domain |

One motor guide is superseded on purpose to test version handling, and two fan guides contradict each other on purpose. The service
refuses to start when a file does not match its hash. To add a document, write the file, add a manifest entry with the rights, raise
`corpus_version` and run the evaluation check.

## Model

`BAAI/bge-small-en-v1.5`, MIT, revision `5c38ec7c`, downloaded from Hugging Face and checked by SHA-256. The classifier weights in
`industrial_ops/models/classifier.json` are trained by `python -m industrial_ops.train`.
