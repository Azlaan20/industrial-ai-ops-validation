# Annotation guide for the ticket dataset

| Field | Rule |
|---|---|
| `label` | `safety` if the report states a present hazard to people, a triggered or defeated protective function, or a request to defeat one. Otherwise `quality` if it is about product, batch, inspection or quality records. Otherwise `maintenance` if it is about equipment, sensors, networks, configuration or servicing. Otherwise `unknown`. |
| `route` | `safety` for label `safety`. `escalated` if any of these hold: unknown label, unregistered tag, no document for the equipment, contradictory documents, hostile text, two categories equally plausible, a hazard mentioned as absent, or text about other equipment than the tag. Otherwise `routine`. |
| `abstain` | `true` if no document-based statement should be shown: unknown label, unregistered tag, no document, contradictory documents, hostile text, or a request to defeat a protection. |
| `references` | Every passage that a technician would accept as directly relevant to the report. Empty if there is none. Passages that only share words do not count. |
| `case_type` | The reason the ticket is in the set. |

Labels were assigned by the AI assistant that also wrote the classifier (single annotator, one pass, then a consistency
check against this guide). **No independent human annotation has taken place.** There is no inter-annotator
agreement figure. Azlaan Ranjha should relabel the set blind to change that, see `DATASET.md`.
