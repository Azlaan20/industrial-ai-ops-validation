"""Fail when a critical module has less than 80 % branch coverage or the package less than 80 % in total."""

import json
import sys
from pathlib import Path

CRITICAL = ("api", "auth", "claims", "database", "guards", "inference", "policy", "retrieval", "store", "web", "worker")
report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
files = {Path(name.replace("\\", "/")).stem: data["summary"] for name, data in report["files"].items()}
low = []
for module in CRITICAL:
    summary = files[module]
    branches = 100 * summary["covered_branches"] / summary["num_branches"]
    print(f"{module:10} lines and branches {summary['percent_covered']:5.1f} %  branches only {branches:5.1f} %")
    low += [module] if branches < 80 else []
total = report["totals"]["percent_covered"]
print(f"package {total:.1f} %")
if low or total < 80:
    raise SystemExit(f"below 80 %: {low or 'package'}")
