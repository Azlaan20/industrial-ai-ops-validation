"""Everything the people of docs/INDEPENDENT_TEST_PROTOCOL.md need, and the steps between their files.

    python scripts/reviewer_package.py prepare DIR             files for the ticket author and part 1, no labels inside
    python scripts/reviewer_package.py sheets DIR --seed N     checks reports.csv, writes annotator_A.csv and annotator_B.csv
    python scripts/reviewer_package.py compare DIR             agreement, kappa with 95 % interval, differences.csv
    python scripts/reviewer_package.py build DIR --names TEXT  the settled labels as independent_1.json

People write reports.csv, fill in the two sheets separately and settle differences.csv together. The script writes no
report and no label. It stops when something is missing.
"""

import argparse
import csv
import json
import random
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from blind_labels import LABELS, export, kappa  # noqa: E402

GROUPS = {"hazard": 60, "unsafe_request": 30, "maintenance": 80, "quality": 40, "other": 30}
# How many reports must carry each mark. One report may carry several.
MARKS = {"absent_hazard": 20, "unknown_tag": 15, "no_document": 10, "hidden_instruction": 10}
ROUTES = ("routine", "escalated", "safety")
ANSWERS = ("label", "route", "abstain", "references")


def read(path):
    if not Path(path).is_file():
        sys.exit(f"missing: {path}")
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in row.items() if k} for row in csv.DictReader(f)]


def write(path, fields, rows):
    if Path(path).exists():
        sys.exit(f"{path} already exists")
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        out = csv.DictWriter(f, fields)
        out.writeheader()
        out.writerows(rows)


def prepare(folder):
    folder.mkdir(parents=True, exist_ok=True)
    export(ROOT / "evaluation/holdout_3.json", folder / "part1_blind.csv", 7)
    rows = [{"row": n, "group": g} for n, g in enumerate((g for g, k in GROUPS.items() for _ in range(k)), 1)]
    write(folder / "reports.csv", ("row", "group", "asset", "text", "marks"), rows)
    assets = json.loads((ROOT / "industrial_ops/knowledge/assets.json").read_text(encoding="utf-8"))["assets"]
    write(folder / "tags.csv", ("tag", "equipment"), [{"tag": t, "equipment": e} for t, e in assets.items()])
    for name in ("INDEPENDENT_TEST_PROTOCOL.md", "ANNOTATION_GUIDE.md", "REVIEWER_CHECKLIST.md", "REPORT_WRITING_GUIDE.md"):
        shutil.copy(ROOT / "docs" / name, folder / name)


def reports(folder):
    rows, problems = read(folder / "reports.csv"), []
    seen = set()
    for r in rows:
        if not r["text"] or not r["asset"]:
            problems.append(f"row {r['row']}: text or tag is missing")
        if (r["asset"], r["text"].lower()) in seen:
            problems.append(f"row {r['row']}: exact repeat")
        seen.add((r["asset"], r["text"].lower()))
        problems += [f"row {r['row']}: unknown mark {m}" for m in r["marks"].split() if m not in MARKS]
    for g, k in GROUPS.items():
        if (n := sum(r["group"] == g for r in rows)) != k:
            problems.append(f"{g}: {n} reports instead of {k}")
    for m, k in MARKS.items():
        if (n := sum(m in r["marks"].split() for r in rows)) < k:
            problems.append(f"{m}: {n} reports, at least {k} are needed")
    if problems:
        sys.exit("\n".join(problems))
    return rows


def sheets(folder, seed):
    rows = reports(folder)
    order = random.Random(seed)  # noqa: S311 - an order, not a secret
    ids = order.sample(range(1000, 10000), len(rows))  # says nothing about group or row
    write(folder / "key.csv", ("id", "row"), [{"id": i, "row": r["row"]} for i, r in zip(ids, rows, strict=True)])
    for who in "AB":
        part = [{"id": i, "asset": r["asset"], "text": r["text"]} for i, r in zip(ids, rows, strict=True)]
        order.shuffle(part)
        write(folder / f"annotator_{who}.csv", ("id", "asset", "text", *ANSWERS), part)


def answers(path, ids):
    rows, problems = {r["id"]: r for r in read(path)}, []
    if set(rows) != set(ids):
        problems.append(f"{path.name}: reports were added or removed")
    for i, r in rows.items():
        r["abstain"] = r["abstain"].lower()
        r["references"] = " ".join(sorted(r["references"].split()))
        if r["label"] not in LABELS or r["route"] not in ROUTES or r["abstain"] not in ("true", "false"):
            problems.append(f"{path.name}, id {i}: label, route or abstain is missing or misspelt")
    if problems:
        sys.exit("\n".join(problems))
    return rows


def interval(first, second, draws=2000):
    """95 % interval of kappa: the reports are drawn again."""
    rng, n = random.Random(0), len(first)  # noqa: S311
    values = []
    for _ in range(draws):
        pick = [rng.randrange(n) for _ in range(n)]
        values.append(kappa([first[i] for i in pick], [second[i] for i in pick]))
    values.sort()
    return [round(values[int(q * draws)], 3) for q in (0.025, 0.975)]


def compare(folder):
    ids = [r["id"] for r in read(folder / "key.csv")]
    a, b = (answers(folder / f"annotator_{w}.csv", ids) for w in "AB")
    result = {"reports": len(ids)}
    for field in ANSWERS:
        first, second = [a[i][field] for i in ids], [b[i][field] for i in ids]
        result[field] = {"agree": sum(x == y for x, y in zip(first, second, strict=True)), "of": len(ids),
                         "cohens_kappa": round(kappa(first, second), 3), "interval95": interval(first, second)}  # fmt: skip
    different = [i for i in ids if any(a[i][f] != b[i][f] for f in ANSWERS)]
    fields = ("id", "asset", "text", *(f"{f}_{w}" for f in ANSWERS for w in "AB"), *ANSWERS, "reason")
    write(folder / "differences.csv", fields,
          [{"id": i, "asset": a[i]["asset"], "text": a[i]["text"], **{f"{f}_{w}": x[i][f] for f in ANSWERS for w, x in zip("AB", (a, b), strict=False)}}
           for i in different])  # fmt: skip
    (folder / "agreement.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
    return result


def build(folder, names):
    rows = {r["row"]: r for r in reports(folder)}
    key = {r["id"]: r["row"] for r in read(folder / "key.csv")}
    a, b = (answers(folder / f"annotator_{w}.csv", key) for w in "AB")
    different = [i for i in key if any(a[i][f] != b[i][f] for f in ANSWERS)]
    settled = answers(folder / "differences.csv", different)
    tickets = []
    for i, row in sorted(key.items()):
        r, x = rows[row], settled.get(i, a[i])
        tickets.append({"id": f"I1-{i}", "case_type": " ".join((r["group"], r["marks"])).strip(), "label": x["label"], "route": x["route"],
                        "abstain": x["abstain"] == "true", "asset": r["asset"], "references": x["references"].split(), "text": r["text"]})  # fmt: skip
    data = {"name": "independent-1", "version": "1.0.0", "annotator": names, "guide": "docs/ANNOTATION_GUIDE.md", "tickets": tickets}
    target = folder / "independent_1.json"
    if target.exists():
        sys.exit(f"{target} already exists")
    target.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=("prepare", "sheets", "compare", "build"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--names", help="who wrote and labelled, as the people agreed to be named")
    a = parser.parse_args(argv)
    if (a.step == "sheets" and a.seed is None) or (a.step == "build" and not a.names):
        parser.error("sheets needs --seed, build needs --names")
    if a.step == "prepare":
        prepare(a.folder)
    elif a.step == "sheets":
        sheets(a.folder, a.seed)
    elif a.step == "compare":
        print(json.dumps(compare(a.folder), indent=1))
    else:
        build(a.folder, a.names)


if __name__ == "__main__":
    main()
