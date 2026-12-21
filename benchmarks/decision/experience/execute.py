"""One model per hosted worker, with all conditions paired by seed and side."""
import argparse
import json
import os
from pathlib import Path
import time

from agent import load_reader
from .audit import independent_score
from .cases import DEFAULT_ARMS, DESIGNS, SEEDS, case
from .trial import require, run, with_examples


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bin", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("size", choices=("4B", "14B"))
    parser.add_argument("indices", nargs="+", type=int, choices=range(1, len(DESIGNS)+1))
    parser.add_argument("output", type=Path)
    parser.add_argument("--default", action="store_true")
    args = parser.parse_args()
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "hosted only")
    reader = load_reader(args.model)
    require(reader[1] == f"Qwen3-{args.size}-Q4_K_M", "wrong model")
    start = time.monotonic()
    for index in args.indices:
        compare(args, reader, index, start)


def compare(args, reader, index, start):
    for block, seed in enumerate(SEEDS[:1] if args.default else SEEDS):
        with (args.output / f"{args.size}-{index}-{seed}.jsonl").open("x") as stream:
            for side in ("AB" if (index+block) % 2 else "BA"):
                task = case(index, side)
                arms = DEFAULT_ARMS if args.default else task.arms
                offset = (block * 2 + int(side == "B") + index) % len(arms)
                order = arms[offset:] + arms[:offset]

                def collect(work, stores):
                    for arm in order:
                        row = run(args.bin, work, stores, task, arm, seed, reader=reader, use_default=args.default)
                        if args.default:
                            independent_score(task, row)
                            replay = run(args.bin, work, stores, task, arm, seed, replay=row, use_default=True)
                            require(replay == row, f"default replay mismatch {task.key} {arm}")
                            row["policy"] = "decision"
                        print(json.dumps(dict(model=reader[1], revision=os.environ["GITHUB_SHA"], **row)),
                              file=stream, flush=True)
                        print(seed, task.key, arm, len(row["steps"]), row["passed"],
                              round(time.monotonic() - start), flush=True)

                with_examples(args.bin, task, collect)


if __name__ == "__main__":
    main()
