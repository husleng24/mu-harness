"""One model and one case per hosted worker, all arms paired by seed and side."""
import argparse
import json
import os
from pathlib import Path
import time

from agent import load_reader
from .cases import DESIGNS, SEEDS, case
from .trial import require, run, with_examples


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bin", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("size", choices=("4B", "14B"))
    parser.add_argument("index", type=int, choices=range(1, len(DESIGNS)+1))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "hosted only")
    reader = load_reader(args.model)
    require(reader[1] == f"Qwen3-{args.size}-Q4_K_M", "wrong model")
    start = time.monotonic()
    for block, seed in enumerate(SEEDS):
        with (args.output / f"{args.size}-{args.index}-{seed}.jsonl").open("x") as stream:
            for side in ("AB" if (args.index+block) % 2 else "BA"):
                task = case(args.index, side)
                offset = (block * 2 + int(side == "B") + args.index) % len(task.arms)
                order = task.arms[offset:] + task.arms[:offset]

                def collect(work, stores):
                    for arm in order:
                        row = run(args.bin, work, stores, task, arm, seed, reader=reader)
                        print(json.dumps(dict(model=reader[1], revision=os.environ["GITHUB_SHA"], **row)),
                              file=stream, flush=True)
                        print(seed, task.key, arm, len(row["steps"]), row["passed"],
                              round(time.monotonic() - start), flush=True)

                with_examples(args.bin, task, collect)


if __name__ == "__main__":
    main()
