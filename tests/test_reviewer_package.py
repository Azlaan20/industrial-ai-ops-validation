"""The files for independent reviewers: complete, blind, and refused when something is missing."""

import csv
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import reviewer_package as package

TRUTH = {"hazard": "safety", "unsafe_request": "safety", "other": "unknown"}


def rewrite(path, change):
    rows = package.read(path)
    fields = list(rows[0])
    for n, r in enumerate(rows):
        change(n, r)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        out = csv.DictWriter(f, fields)
        out.writeheader()
        out.writerows(rows)


def test_the_whole_way_from_reports_to_a_test_set(tmp_path):
    package.main(["prepare", str(tmp_path)])
    with pytest.raises(SystemExit):  # nobody has written a report yet
        package.main(["sheets", str(tmp_path), "--seed", "3"])

    def author(n, r):
        marks = [m for m, k in package.MARKS.items() if n < k]
        r.update(asset="PUMP-101", text=f"made-up test sentence {n} {r['group']}", marks=" ".join(marks))

    rewrite(tmp_path / "reports.csv", author)
    package.main(["sheets", str(tmp_path), "--seed", "3"])
    for who in "AB":
        text = (tmp_path / f"annotator_{who}.csv").read_text(encoding="utf-8-sig")
        assert "marks" not in text and "group" not in text and text.count("\n") == 241
    assert [r["id"] for r in package.read(tmp_path / "annotator_A.csv")] != [r["id"] for r in package.read(tmp_path / "annotator_B.csv")]
    with pytest.raises(SystemExit):  # empty sheets
        package.compare(tmp_path)

    def label(slip):
        def fill(n, r):
            group = r["text"].split()[-1]
            r.update(label=TRUTH.get(group, group), route="routine", abstain="FALSE", references="M-VIB-01 M-PUMP-01")
            if n < slip:
                r["label"] = "unknown" if r["label"] != "unknown" else "quality"

        return fill

    rewrite(tmp_path / "annotator_A.csv", label(0))
    rewrite(tmp_path / "annotator_B.csv", label(12))
    result = package.compare(tmp_path)
    assert result["label"]["agree"] == 228 and result["route"]["agree"] == 240
    low, high = result["label"]["interval95"]
    assert low < result["label"]["cohens_kappa"] < high < 1

    with pytest.raises(SystemExit):  # the differences are not settled
        package.main(["build", str(tmp_path), "--names", "test"])
    rewrite(tmp_path / "differences.csv", lambda n, r: r.update({f: r[f + "_A"] for f in package.ANSWERS}))
    package.main(["build", str(tmp_path), "--names", "test"])
    tickets = json.loads((tmp_path / "independent_1.json").read_text(encoding="utf-8"))["tickets"]
    assert len(tickets) == 240 and sum(t["label"] == "safety" for t in tickets) == 90
    assert tickets[0]["references"] == ["M-PUMP-01", "M-VIB-01"] and tickets[0]["abstain"] is False
