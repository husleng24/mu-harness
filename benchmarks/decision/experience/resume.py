"""Test the same evidence presentations at every first DM rebuild in the default Qwen study."""
import argparse
import json
import os
from pathlib import Path

from agent import load_reader, render
from .audit import SIZES, independent_score, lines
from .cases import DEFAULT_ARMS, SEEDS, case
from .role import BOUNDARY, CONDITIONS, exchange, present
from .trial import digest, require, run, with_examples

DM_REV = "02cca2c2fccafe2af406d1ebf6c8bd01bf20e3ee"
MODES = ("unchanged", "revision", *CONDITIONS)


def participants(folder, size, index):
    path = folder / f"default-{size}-{(index-1)%3+1}" / f"{size}-{index}-{SEEDS[0]}.jsonl"
    rows = lines(path.read_bytes())
    require(len(rows) == 6 and {(r["case"], r["arm"]) for r in rows} ==
            {(f"{index:02}{s}", a) for s in "AB" for a in DEFAULT_ARMS}, "missing parent")
    for r in rows:
        require(r["model"] == f"Qwen3-{size}-Q4_K_M" and r["revision"] == DM_REV and
                r["seed"] == SEEDS[0] and r["policy"] == "decision", "wrong parent")
    return [r for r in rows if len(r["steps"]) > BOUNDARY]


def compare(directory, task, parent, order, reader, work, stores, stream):
    seed = parent["seed"]
    history = parent["steps"]
    args = directory, work, stores, task, parent["arm"], seed
    first = set()
    for mode in order:
        def project(body, turn):
            if turn <= BOUNDARY:
                require(digest(body) == history[turn]["frame"], "parent frame changed")
                if reader:
                    require(digest(render(reader[2], body)) == history[turn]["prompt"], "parent prompt changed")
            if turn < BOUNDARY:
                return body, history[turn]
            return present(body, exchange(body), mode), None

        source = dict(reader=reader) if reader else dict(plan=["SCRIPT"]*(BOUNDARY+1))
        row = run(*args, **source, use_default=True, intervention=project)
        require(row["steps"][:BOUNDARY] == history[:BOUNDARY], "different actions or receipts")
        require(run(*args, replay=row, use_default=True, intervention=project) == row, "replay mismatch")
        independent_score(task, row)
        start = row["steps"][BOUNDARY]
        field = "prompt" if reader else "frame"
        require((start[field] == history[BOUNDARY][field]) == (mode == "unchanged"), "unexpected contrast")
        first.add(start[field])
        if reader:
            print(json.dumps(dict(model=reader[1], revision=os.environ["GITHUB_SHA"], condition=mode,
                                  parent=digest(parent), **row)), file=stream, flush=True)
            print(task.key, parent["arm"], mode, row["passed"], len(row["steps"]), flush=True)
    require(len(first) == len(order), "identical treatment inputs")


def block(args, size, idx, reader, stream):
    rows = participants(args.source, size, idx)
    for i, parent in enumerate(rows):
        task = case(idx, parent["case"][-1])
        start = (i+idx) % len(MODES)
        order = MODES[start:] + MODES[:start]
        with_examples(args.directory, task, lambda work, stores:
                      compare(args.directory, task, parent, order, reader, work, stores, stream))
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("--hosted", nargs=4, metavar=("MODEL", "SIZE", "INDEX", "OUT"))
    args = parser.parse_args()
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "hosted only")
    if args.hosted:
        path, size, idx, out = args.hosted
        reader = load_reader(Path(path))
        require(size in SIZES and reader[1] == f"Qwen3-{size}-Q4_K_M", "wrong reader")
        with Path(out).open("x") as stream:
            require(block(args, size, int(idx), reader, stream), "no eligible history")
    else:
        for size, expected in (("14B", 18), ("4B", 8)):
            selected = {i: block(args, size, i, None, None) for i in range(1, 13)}
            require(sum(selected.values()) == expected and {k for k in selected if selected[k]} == {3, 6, 10},
                    "incomplete cohort")
            print(size, selected)
