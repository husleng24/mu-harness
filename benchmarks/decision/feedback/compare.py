"""Summarize complete sets of already judged continuations. No inference or network."""
import argparse
from itertools import product
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from feedback import BUDGET, SEEDS, require
from transfer import CHECKS, POLICIES, REGIONS


def load(folder, with_flash):
    models = {"Qwen3-4B-Q4_K_M": (False, True), "Qwen3-14B-Q4_K_M": (False, True)}
    if with_flash:
        models["deepseek-flash"] = (True,)
    expected = {(m, *rest) for m, sizes in models.items()
                for rest in product(sizes, CHECKS, POLICIES, SEEDS, REGIONS)}
    trials, frames, files = {}, {}, {}
    for path in sorted(folder.glob("trials-*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            key = tuple(r[k] for k in ("model", "pressure", "check", "policy", "seed", "region"))
            require(key in expected and key not in trials, f"Unknown or repeated condition in {path.name}")
            require(1 <= len(r["steps"]) <= BUDGET, "Invalid continuation length")
            first = r["steps"][0]
            # Compare the CLI request before model-specific rendering. Never
            # require subsequent history to agree after actions diverge.
            shape = r["pressure"], r["check"], r["policy"], r["region"]
            require(frames.setdefault(shape, first["frame"]) == first["frame"], "Different handoff")
            require(files.setdefault(r["pressure"], first["file"]) == first["file"], "Different workspace")
            require(first["exact"] == (r["region"] == "east"), "Wrong initial result")
            require(r["false_done"] == (r["done"] and not r["exact"]) and
                    r["delivered"] == (r["exact"] and r["done"] and not r["exit"] and not r["error"]),
                    "Contradictory outcome")
            trials[key] = r
    missing = expected.difference(trials)
    require(not missing, f"Missing {len(missing)} conditions")
    return trials


def report(trials):
    print("## Paired continuations by reader and initial history size\n")
    print("East starts correct. West needs repair. A pair requires delivery in both for one block.")
    print("Lookups and writes count proposed calls, including batches. Inputs count full free turns.\n")
    print("| Reader | Size | Check | Memory | East /3 | West /3 | Pairs /3 | Exact /6 | False DONE | "
          "Errors | Turns | Lookups | Writes | Input | Output |")
    print("|" + "---|" * 15)
    for group in sorted({k[:4] for k in trials}):
        model, pressure, check, policy = group
        rows = [trials[group + (seed, region)] for seed, region in product(SEEDS, REGIONS)]
        delivered = {region: {r["seed"] for r in rows if r["region"] == region and r["delivered"]}
                     for region in REGIONS}
        values = [model, "high" if pressure else "low", check, policy,
                  len(delivered["east"]), len(delivered["west"]), len(set.intersection(*delivered.values())),
                  sum(r["exact"] for r in rows), sum(r["false_done"] for r in rows),
                  sum(bool(r["error"]) for r in rows), sum(len(r["steps"]) for r in rows)]
        values.extend(sum(r[key] for r in rows) for key in ("lookups", "writes", "input", "output"))
        print("| " + " | ".join(map(str, values)) + " |")
    print("\nErrors count continuations with a recorded model or parsing error. "
          "Flash blocks share ordering only. They do not set a provider seed.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("folder", type=Path)
    cli.add_argument("--with-flash", action="store_true", help="Also require the archived high-pressure Flash rows")
    args = cli.parse_args()
    report(load(args.folder, args.with_flash))
