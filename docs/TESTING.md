# Testing

```
uv run pytest -n auto --ignore=tests/browser --cov        # UNITCOUNT tests
uv run --group browser playwright install chromium
uv run --group browser pytest tests/browser               # 18 tests, 9 of them for the online demo
uv run python n8n/run_local.py --n8n <path to n8n>        # 12 scenarios
uv run python scripts/check_evaluation.py                 # repeats all recorded results
uv run python scripts/export_figures.py --check           # published figures match the results
uv run python scripts/build_demo.py data --check          # online demo shows what the engine calculates
uv run python scripts/attack_test.py evaluation/attack_5.json   # careless reviewers against the interface
uv run zizmor --offline .github                           # workflow security lint
```

Results of 2026-12-23: all pass on Windows 11 (Python 3.11). Unit, integration, n8n and evaluation runs also pass on Ubuntu 22.04
(Python 3.12). CI passes on GitHub as well: Python 3.11 and 3.13 on
Windows and Linux, Linux browsers and containers.

| Critical module | Branch coverage | | Critical module | Branch coverage |
|---|---|---|---|---|
| retrieval, guards, worker | 100 % | | database | 90 % |
| policy | 100 % | | web | 89 % |
| claims, store | 94 % | | inference | 88 % |
| | | | api, auth | 83 % |

`scripts/check_coverage.py` fails below 80 %. The embedding tests skip themselves when the model is not installed.

Every page of the online demo was scanned with axe-core 4 in the light and the dark theme (WCAG 2.2 AA rules): no findings. An automatic scan
finds only part of all accessibility problems.

`test_approval_safety.py` tries to approve reports with every account, after corrections, from outdated data, and past the API directly in the database. It also checks that the closed list holds nothing
that opens, removes, bypasses or runs something. `tests/data/approval_probes.json` adds 36 unsafe and 24 harmless texts. They were written by the author of the rules. The
first run blocked 32 of 36, and the rules were then extended, so they show that nothing gets worse and nothing more. Two harmless probes are treated as unsafe requests by mistake.

`test_approval_validity.py` changes order, tag, category, approver, rules or time after an approval, lets workers crash or run late, and expects that nothing outdated is executed.
`tests/data/unsafe_wordings.json` holds 120 unsafe and 60 harmless texts in three sets with the result of each first run.

## What happened to the starter's 46 tests

They all passed before any change. The 16 engine tests still run unchanged in `test_starter_engine.py`, because the starter's engine is
kept as a baseline. The 30 API tests were replaced: the two shared keys, the page and the automatic dispatch they checked no longer exist.

| Starter tests | Replaced by |
|---|---|
| Health, page, manuals | `test_api.py`: health and headers. Browser suite |
| Anonymous, wrong key, missing key, roles (8 tests) | `test_auth.py`: every endpoint with every role and without identity |
| Bad asset, short, long, control characters, missing key | `test_api.py`: invalid reports, idempotency key bounds |
| Replay, conflict, concurrent replay | `test_api.py`: same names in substance |
| Approve, reject, second decision, not found | `test_state_machine.py`, `test_api.py` |
| High risk and unknown need review | `test_state_machine.py`. Stricter: routine reports need review too |
| Audit creation and role | `test_state_machine.py`, `test_auth.py` |
| Dispatch, retry, dead letter after three | `test_worker.py`. Now four attempts with waiting time |

## Bugs that only real runs found

- The n8n workflow used a status name that the API does not have. Every simulated check had passed.
- A fresh Windows clone did not start, because Git changed the line endings of hash-checked files.
- The demo crashed with a raw traceback on a leftover starter database. It now says what to do.
