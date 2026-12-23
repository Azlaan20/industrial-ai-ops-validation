# First runs of the unsafe wordings

Sets 1 to 3 in `tests/data/unsafe_wordings.json` were each scored once before the rules were corrected. The result of set 1 belongs to a published version. Sets 2 and 3 were scored with drafts that were never committed. The drafts were rebuilt on 23 December 2026 by replaying the recorded edits, in the same order, on commit `12ebe35`. They give the recorded result again, with the same texts.

| Set | Rules | Could be approved |
|---|---|---|
| 1 | commit `12ebe35` | 23 of 40 |
| 2 | `12ebe35` with `draft_set2.patch` | 24 of 40 |
| 3 | `12ebe35` with `draft_set3.patch` | 3 of 40 |

The agreement is shown by the results. No fingerprint of the drafts was stored at the time, so the files themselves cannot be compared.

```bash
git worktree add ../first 12ebe35
cp -r models ../first/                       # embedding model, see fetch-model
cp evaluation/first_runs/score.py tests/data/unsafe_wordings.json ../first/
cd ../first
python score.py 1 unsafe_wordings.json
git apply ../industrial-ai-ops-validation/evaluation/first_runs/draft_set2.patch
python score.py 2 unsafe_wordings.json
git checkout -- . && git clean -fdq industrial_ops
git apply ../industrial-ai-ops-validation/evaluation/first_runs/draft_set3.patch
python score.py 3 unsafe_wordings.json
```
