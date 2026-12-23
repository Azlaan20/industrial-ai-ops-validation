# Progress log

| When | What | Evidence |
|---|---|---|
| 2026-12-21, evening | Handover checked, starter imported and repeated: 46/46 tests, same metrics | `4403bcf` |
| | Gates declared, first candidate, first test set frozen and scored: missed clearly | `43fc0eb` to `f7ab42c` |
| | Local embeddings, second set: safety met, macro-F1 and grounding missed | `83fb743`, `78cf5a7` |
| 2026-12-22, night | Third and last round: macro-F1 0.8487, safety 14/15. Tuning closed | `31eaaeb`, `bd55030` |
| | API, dashboard, worker, tests, browser tests | `45f55c2`, `854f6c2` |
| | Workflow run on a real n8n. A wrong status name found and fixed | `ab4c7a5`, [record](n8n_run.json) |
| | Linux run, clean Windows clone. Line ending fault found and fixed | `d265ff1` |
| | Real local language model scored: worse than without, stays off | `holdout_3_llm.json` |
| | Containers, CI, documentation, status | [STATUS.md](STATUS.md) |
| | Published on GitHub, all CI jobs pass, one CodeQL finding explained in SECURITY.md | [workflows](../.github/workflows) |
| 2026-12-23 | Closed list of work orders instead of approving free words, two new frozen test sets and 100 new attacks: safety, macro-F1 and grounding met, retrieval missed (0.859) | `holdout_5_final.json`, `attack_4.json`, `attack_5.json` |
| 2026-12-23 | Search with labelled old reports, sixth frozen test set: all measured gates met for the first time. Attack sets and language model repeated | `holdout_6_first_score.json` |
| | Write errors under load found and fixed, n8n repeated with interruptions | `load_test_before_queue.json`, `load_test.json`, [record](n8n_run.json) |

Commit messages and author emails were cleaned up before the pull request. Dates stayed the same, the hashes changed, so two commit
messages still name old ones.

## Open

- Human review of code and labels.

Paid services used: none.
