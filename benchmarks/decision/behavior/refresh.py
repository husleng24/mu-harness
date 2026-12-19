"""Secondary test. Hold the first decision fixed and repeat only the task after free tool calls."""
import argparse
from itertools import product
import os
from pathlib import Path
import random

from agent import load_reader
from paired import compact
from .cases import SEEDS, fixture
from .display import digest
from .trial import require, run

CASES = ("03", "04", "05", "07", "08", "09")


def check(peer, case, side):
    initial = run(peer, case, side, "linked", 31)
    row = run(peer, case, side, "refresh", 31)
    require(row["passed"] and initial["passed"], "Invalid reference")
    require(row["preflight"] == initial["preflight"] and row["steps"][0] == initial["steps"][0],
            "The first prompt must be identical")
    require(len(row["steps"]) == len(initial["steps"]), "Unexpected conversation length")
    for a, b in zip(initial["steps"][1:], row["steps"][1:]):
        require(a["frame"] == b["frame"] == a["presented"] != b["presented"],
                "Unexpected change to the CLI input")
        require(b["facts"] == digest([fixture(case, side).task]), "Reminder differs from task")
        require(a["receipts"] == b["receipts"] and a["workspace"] == b["workspace"], "Script drift")
    return row


def execute(args):
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "Hosted only")
    items = list(product(CASES, "AB"))
    if args.model:
        reader = load_reader(args.model)
        require(args.seed in SEEDS and reader[1] == f"Qwen3-{args.size}-Q4_K_M", "Unexpected model or seed")
        random.Random(f"refresh/{args.seed}").shuffle(items)
    with args.output.open("x") as out:
        for case, side in items:
            row = (run(args.peer, case, side, "refresh", args.seed, reader) if args.model else
                   check(args.peer, case, side))
            print(compact(row), file=out, flush=True)
            print(case, side, len(row["steps"]), row["passed"], row["error"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("peer", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--size", choices=("4B", "14B"))
    parser.add_argument("--seed", type=int, choices=SEEDS)
    parser.add_argument("--model", type=Path)
    execute(parser.parse_args())
