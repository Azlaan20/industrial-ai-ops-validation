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

Commit messages and author emails were cleaned up before the pull request. Dates stayed the same, the hashes changed, so two commit
messages still name old ones.

## Open

- Push, pull request and CI: need the owner's GitHub access.
- Human review of code and labels.

Paid services used: none.

## Publish

1. Create an empty public repository `industrial-ai-ops-validation` on GitHub, without README or licence.
2. `git remote add origin https://github.com/Azlaan20/industrial-ai-ops-validation.git`
3. `git push -u origin main phase1/implementation`
4. Open a pull request from `phase1/implementation` to `main`. CI and CodeQL start on their own.
5. Merge only when every job is green, then update `STATUS.md`.
