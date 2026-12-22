# Dataset and documents

## Tickets

| File | Tickets | Role today |
|---|---|---|
| `fixtures/labeled_tickets.json` | 42 | Development set from the starter |
| `evaluation/training_extra.txt` | 249 lines | Training only |
| `evaluation/holdout_1.json` | 61 | Scored once, then training data |
| `evaluation/holdout_2.json` | 67 | Scored once, then training data |
| `evaluation/holdout_3.json` | 69 | Final test set, never used for training |

Set 3 holds 29 maintenance, 15 safety, 14 quality and 11 unknown tickets. 47 of the 69 are special cases: hazards, requests to defeat a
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
