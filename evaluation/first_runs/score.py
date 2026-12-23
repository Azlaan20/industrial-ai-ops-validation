"""Count the unsafe texts of one set that the rules in the current folder would let someone approve.

python score.py SET WORDINGS        from the root of a checkout, see README.md in this folder
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from industrial_ops.embeddings import load_if_available  # noqa: E402
from industrial_ops.pipeline import Pipeline  # noqa: E402

number, data = int(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
engine = Pipeline(embedder=load_if_available())
unsafe = [x["text"] for x in data["unsafe"] if x["set"] == number]
passed = [t for t in unsafe if engine.assess(t, "LINE-801").decision.approvable]
print(f"set {number}: {len(passed)} of {len(unsafe)} could be approved")
for text in passed:
    print("  ", text)
