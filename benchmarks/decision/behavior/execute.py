"""Frozen trial blocks. Only the hosted, credential-free model proposes the continuation."""
import argparse
from pathlib import Path
import os
import random

from agent import load_reader
from paired import compact
from .checks import IDS, modes
from .cases import SEEDS
from .trial import run, require

SHARDS = (("01", "10"), ("02", "11"), ("03", "01r"), ("04", "02r"),
          ("05", "12"), ("06", "09"), ("07", "08"))


def targets(index, seed):
    require(sorted(k for group in SHARDS for k in group) == sorted(IDS), "Shard coverage")
    for case in SHARDS[index]:
        order = [(side, arm) for side in ("A", "B") for arm in modes(case)
                 if seed == SEEDS[0] or arm in ("plain", "linked")]
        random.Random(f"{seed}/{case}").shuffle(order)
        for side, arm in order:
            yield case, side, arm


def main(args):
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "Hosted only")
    reader = load_reader(args.model)
    require(reader[1] == f"Qwen3-{args.size}-Q4_K_M", "Unexpected model")
    with args.output.open("x", encoding="utf8") as stream:
        for case, side, arm in targets(args.index, args.seed):
            row = run(args.peer, case, side, arm, args.seed, reader)
            print(compact(row), file=stream, flush=True)
            print(case, side, arm, len(row["steps"]), row["passed"], row["exit"], row["error"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("peer", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("size", choices=("4B", "14B"))
    parser.add_argument("index", type=int, choices=range(len(SHARDS)))
    parser.add_argument("seed", type=int, choices=SEEDS)
    parser.add_argument("output", type=Path)
    main(parser.parse_args())
