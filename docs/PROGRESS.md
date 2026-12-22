# Progress log

| When | What | Evidence |
|---|---|---|
| 2026-12-21, evening | Handover checked, starter imported and repeated: 46/46 tests, same metrics | `d0dbdc3` |
| | Gates declared, first candidate, first test set frozen and scored: missed clearly | `d1f65d3` to `06d1bb5` |
| | Local embeddings, second set: safety met, macro-F1 and grounding missed | `9e8b636`, `ca53e11` |
| 2026-12-22, night | Third and last round: macro-F1 0.8487, safety 14/15. Tuning closed | `4d6c244`, `cd5d972` |
| | API, dashboard, worker, tests, browser tests | `d692f43`, `04c1bb1` |
| | Workflow run on a real n8n. A wrong status name found and fixed | `f33c09f`, [record](n8n_run.json) |
| | Linux run, clean Windows clone. Line ending fault found and fixed | `ba0ef7a` |
| | Real local language model scored: worse than without, stays off | `holdout_3_llm.json` |
| | Containers, CI, documentation, status | [STATUS.md](STATUS.md) |

Before the first push, the author's email in all commits was replaced by GitHub's no-reply address. Dates and content stayed the same, the
hashes changed. Two commit messages still name old ones: `0a4f2af` is now `d864221` and `de0eb6a` is now `06d1bb5`.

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
