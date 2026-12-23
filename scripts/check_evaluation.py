"""Repeat the recorded evaluations and compare them.

Exact: the starter baseline, every decision, category and rank order, and the workflow outcomes.
Not compared: latency and memory, which depend on the machine, and the last digits of scores, which
depend on the CPU's floating point path.
"""

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parents[1]
RESULTS = ROOT / "evaluation" / "results"
sys.path.insert(0, str(ROOT))


def differences(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for key in a.keys() | b.keys():
            yield from differences(a.get(key), b.get(key), f"{path}/{key}")
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b, strict=True)):
            yield from differences(x, y, f"{path}/{i}")
    elif isinstance(a, float) and isinstance(b, float):
        if abs(a - b) > 1e-3:
            yield f"{path}: {a} != {b}"
    elif a != b:
        yield f"{path}: {str(a)[:80]} != {str(b)[:80]}"


def benchmark(number):
    from industrial_ops.benchmark import evaluate
    from industrial_ops.embeddings import load_if_available

    embedder = load_if_available()
    if embedder is None:
        raise SystemExit("run `python -m industrial_ops.cli fetch-model` first")
    result = evaluate(ROOT / "evaluation" / f"holdout_{number}.json", None, 1, embedder)[0]
    note = "Regression reference after tuning. Not a holdout score: see the *_first_score and *_final files."
    return f"holdout_{number}_current", {"note": note, **json.loads(json.dumps(result))}


def workflow(number):
    from industrial_ops.workflow_benchmark import evaluate

    result = evaluate(ROOT / "evaluation" / f"holdout_{number}.json")
    result.pop("timing")
    result["audit_chain_intact"].pop("head")
    return f"workflow_{number}", json.loads(json.dumps(result))


def starter(_):
    from industrial_ops.evaluate import evaluate

    result = evaluate()
    return "starter", {k: v for k, v in result.items() if "latency" not in k}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--record", action="store_true", help="replace the recorded current results")
    args = parser.parse_args()
    bad = 0
    with ProcessPoolExecutor(2) as pool:
        jobs = [pool.submit(starter, 0)] + [pool.submit(f, n) for n in (1, 2, 3, 4, 5, 6) for f in (benchmark, workflow)]
        for job in jobs:
            name, result = job.result()
            # The starter is compared with the values that came with it.
            target = ROOT / "docs/baseline/evaluation_captured.json" if name == "starter" else RESULTS / f"{name}.json"
            text = json.dumps(result, indent=1, ensure_ascii=False) + "\n"
            if args.record and name != "starter":
                target.write_text(text, encoding="utf-8", newline="\n")
            if args.out:
                args.out.mkdir(parents=True, exist_ok=True)
                (args.out / f"{name}.json").write_text(text, encoding="utf-8", newline="\n")
            expected = json.loads(target.read_text(encoding="utf-8"))
            if name == "starter":
                expected = {k: v for k, v in expected.items() if "latency" not in k and k != "environment"}
            found = list(differences(expected, result))
            print(f"{name}: {'same as recorded' if not found else f'{len(found)} differences'}")
            print("\n".join(found[:10]), end="\n" if found else "")
            bad += bool(found)
    return bool(bad)


if __name__ == "__main__":
    raise SystemExit(main())
