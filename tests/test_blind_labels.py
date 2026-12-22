"""The relabelling tool: blind on the way out, strict on the way back."""

import csv
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("blind_labels", ROOT / "scripts/blind_labels.py")
blind = importlib.util.module_from_spec(spec)
spec.loader.exec_module(blind)
SET = ROOT / "evaluation/holdout_3.json"


def fill(path, change=lambda n, t: (t["label"], t["abstain"])):
    known = {blind.key(t): t for t in blind.tickets(SET)}
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for n, r in enumerate(rows):
        r["label"], r["abstain"] = change(n, known[blind.key(r)])
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        out = csv.DictWriter(f, blind.FIELDS)
        out.writeheader()
        out.writerows(rows)


def test_export_reveals_nothing(tmp_path):
    target = tmp_path / "blind.csv"
    blind.main(["export", str(SET), str(target), "--seed", "7"])
    with open(target, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 69 and tuple(rows[0]) == blind.FIELDS and not any(r["label"] or r["abstain"] for r in rows)
    assert "H3-" not in target.read_text(encoding="utf-8-sig")
    assert [r["text"] for r in rows] != [t["text"] for t in blind.tickets(SET)]
    with pytest.raises(SystemExit):
        blind.main(["export", str(SET), str(target), "--seed", "7"])


def test_agreement(tmp_path):
    target, out = tmp_path / "blind.csv", tmp_path / "result.json"
    blind.main(["export", str(SET), str(target), "--seed", "7"])
    with pytest.raises(SystemExit):
        blind.main(["score", str(SET), str(target)])
    fill(target)
    assert blind.compare(SET, target)["label"] == {"agree": 69, "of": 69, "cohens_kappa": 1.0}
    fill(target, lambda n, t: ("unknown" if n == 0 and t["label"] != "unknown" else "safety" if n == 0 else t["label"], t["abstain"]))
    blind.main(["score", str(SET), str(target), "--out", str(out)])
    result = json.loads(out.read_text())
    assert result["label"]["agree"] == 68 and len(result["disagreements"]) == 1


def test_kappa_known_value():
    # 20 yes/yes, 15 no/no, 5 yes/no, 10 no/yes: observed 0.7, expected 0.5
    first = ["y"] * 25 + ["n"] * 25
    second = ["y"] * 20 + ["n"] * 5 + ["y"] * 10 + ["n"] * 15
    assert blind.kappa(first, second) == pytest.approx(0.4)
