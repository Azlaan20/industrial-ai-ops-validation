"""Second labels for a ticket set, made without seeing the first ones.

    python scripts/blind_labels.py export evaluation/holdout_3.json blind.csv --seed 7
    python scripts/blind_labels.py score evaluation/holdout_3.json blind.csv --out agreement.json

`export` writes the texts in a shuffled order, without labels, case types or original IDs. A person fills in `label` and
`abstain` by following docs/ANNOTATION_GUIDE.md. `score` refuses an incomplete file and reports agreement and Cohen's kappa.
It never changes the ticket set. The original labels stay as they are, disagreements are listed for discussion.
"""

import argparse
import csv
import hashlib
import json
import random
import sys
from collections import Counter
from pathlib import Path

LABELS = ("maintenance", "quality", "safety", "unknown")
FIELDS = ("row", "asset", "text", "label", "abstain")


def tickets(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))["tickets"]


def key(ticket):
    return hashlib.sha256(f"{ticket['asset']}\n{ticket['text']}".encode()).hexdigest()


def export(dataset, target, seed):
    if Path(target).exists():
        sys.exit(f"{target} already exists")
    rows = tickets(dataset)
    random.Random(seed).shuffle(rows)  # noqa: S311 - an order, not a secret
    with open(target, "w", encoding="utf-8-sig", newline="") as f:
        out = csv.DictWriter(f, FIELDS)
        out.writeheader()
        for n, t in enumerate(rows, 1):
            out.writerow({"row": n, "asset": t["asset"], "text": t["text"], "label": "", "abstain": ""})


def kappa(first, second):
    n = len(first)
    observed = sum(a == b for a, b in zip(first, second, strict=True)) / n
    a, b = Counter(first), Counter(second)
    expected = sum(a[c] * b[c] for c in a) / n**2
    return 1.0 if expected == 1 else (observed - expected) / (1 - expected)


def compare(dataset, filled):
    known = {key(t): t for t in tickets(dataset)}
    with open(filled, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    pairs, problems = [], []
    for r in rows:
        ticket = known.pop(key(r), None)
        label, abstain = (r["label"] or "").strip().lower(), (r["abstain"] or "").strip().lower()
        if ticket is None:
            problems.append(f"row {r['row']}: text or tag was changed or repeated")
        elif label not in LABELS or abstain not in ("true", "false"):
            problems.append(f"row {r['row']}: label must be one of {', '.join(LABELS)} and abstain true or false")
        else:
            pairs.append((ticket, label, abstain == "true"))
    problems += [f"missing: {t['id']}" for t in known.values()]
    if problems:
        sys.exit("\n".join(problems))
    result = {"tickets": len(pairs), "dataset_sha256": hashlib.sha256(Path(dataset).read_bytes()).hexdigest()}
    for name, first, second in (
        ("label", [t["label"] for t, _, _ in pairs], [x for _, x, _ in pairs]),
        ("abstain", [t["abstain"] for t, _, _ in pairs], [x for _, _, x in pairs]),
        ("safety_or_not", [t["label"] == "safety" for t, _, _ in pairs], [x == "safety" for _, x, _ in pairs]),
    ):
        agree = sum(a == b for a, b in zip(first, second, strict=True))
        result[name] = {"agree": agree, "of": len(pairs), "cohens_kappa": round(kappa(first, second), 3)}
    result["disagreements"] = sorted(
        (
            {"id": t["id"], "first": [t["label"], t["abstain"]], "second": [label, abstain]}
            for t, label, abstain in pairs
            if (t["label"], t["abstain"]) != (label, abstain)
        ),
        key=lambda d: d["id"],
    )
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    e = commands.add_parser("export")
    s = commands.add_parser("score")
    for p in (e, s):
        p.add_argument("dataset")
        p.add_argument("csv")
    e.add_argument("--seed", type=int, required=True)
    s.add_argument("--out")
    args = parser.parse_args(argv)
    if args.command == "export":
        return export(args.dataset, args.csv, args.seed)
    text = json.dumps(compare(args.dataset, args.csv), indent=1)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
