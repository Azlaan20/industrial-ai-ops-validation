# Contributing

```
uv sync --group browser
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest -n auto --ignore=tests/browser
```

- Never commit real reports, names, manuals you have no rights to, or credentials.
- Do not edit the files in `evaluation/FROZEN_SHA256.txt` or the recorded first and final scores.
- A change to classifier, retrieval or policy needs a new `ENGINE_VERSION`, a run of `scripts/check_evaluation.py --record` and a word
  in the changelog about why results moved. A new accuracy claim needs a new, unseen test set.
- An API change needs `python -m industrial_ops.cli openapi > docs/openapi.json`.
- A new action needs a row in the permission matrix. The tests fail without one.
- Real dispatch targets are out of scope.
