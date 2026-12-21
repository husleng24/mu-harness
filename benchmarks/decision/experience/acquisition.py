"""Isolate the documented find_paths syntax when gathering real, operator-accepted examples."""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile

from agent import load_reader
from .audit import SIZES, lines
from .cases import SEEDS
from .inventory import sources
from .repository import BASE, FAMILIES, accept, episode, path
from .trial import require

DESCRIPTION = ("Find non-hidden files and directories. Set directory to '.' for root or a relative folder. "
               "Use a basename pattern ('*' lists one level). Only * is a wildcard. "
               "The only allowed slash in pattern is in the optional '**/' prefix for recursion. "
               "For names containing abc anywhere under '.', use '**/*abc*'. "
               "Recursion stops at node_modules unless targeted directly. Narrow the directory when incomplete.")


def explain(body, turn):
    shown = deepcopy(body)
    tool, = [item for item in shown["tools"] if item["name"] == "find_paths"]
    require(tool["description"] != DESCRIPTION, "control already has the new description")
    tool["description"] = DESCRIPTION
    return shown, None


def acquire(args, corpus, seed, reader, explain_syntax, replay=None):
    family = args.family
    layout, training, targets = FAMILIES[family]
    hidden = {path(family, k) for k in targets}
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], prefix="mu-exp-") as root, \
            tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], prefix="mu-store-") as directory:
        work, store = Path(root), Path(directory)
        for p, data in corpus.items():
            if p not in hidden:
                (work / p).parent.mkdir(exist_ok=True)
                (work / p).write_bytes(data)
        row = episode(args.bin, work, store, family, training, "store", {}, seed, reader, replay,
                      False, explain if explain_syntax else None)
        admitted = accept(args.bin / "harness/mu", work, store, family, row)
        # Prove that the claimed examples suffice for a real projection.
        # This scripted probe is never scored as another model trajectory.
        subject = targets[0]
        name = path(family, subject)
        (work / name).write_bytes(corpus[name])
        probe = episode(args.bin, work, store, family, (subject,), "experience", admitted,
                        seed, None, None, False)
        ready = len(admitted) == 2
        require(probe["candidate"] == (layout.format(subject) if ready else None), "unexpected candidate")
        return dict(variant="grammar" if explain_syntax else "original", seed=seed, family=family, tree=BASE,
                    accepted=admitted, ready=ready, next_candidate=probe["candidate"], **row)


def compare(args, reader, output):
    corpus = sources(args.tree)
    for i, seed in enumerate(SEEDS if reader else SEEDS[:1]):
        pair = {}
        for use in ((True, False) if (i + (args.family == "tests")) % 2 else (False, True)):
            row = acquire(args, corpus, seed, reader, use)
            require(row == acquire(args, corpus, seed, None, use, row), "different acquisition replay")
            pair[use] = row
        old, new = pair[False], pair[True]
        a, b = old["steps"][0], new["steps"][0]
        require(old["source"] == new["source"] and a["initial"] == b["initial"] and
                a["frame"] != b["frame"] and a["tools"] != b["tools"], "not a matched tool change")
        if reader:
            size = os.environ["SIZE"]
            key = f"{size}-{args.family}-{seed}"
            prior = lines((args.prior / ("source-"+key) / (key+".jsonl")).read_bytes())[0]
            require(prior["model"] == reader[1] and prior["source"] == old["source"] and prior["arm"] == "store"
                    and prior["tree"] == BASE and prior["seed"] == seed and
                    a["prompt"] == prior["steps"][0]["prompt"] != b["prompt"], "different baseline")
            for r in pair.values():
                print(json.dumps(dict(model=reader[1], revision=os.environ["GITHUB_SHA"], **r)), file=output, flush=True)
        else:
            require(old["passed"] and old["ready"] and new["passed"] and new["ready"], "invalid fixture")
        print(args.family, seed, old["ready"], new["ready"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("bin", type=Path)
    p.add_argument("tree", type=Path)
    p.add_argument("family", choices=FAMILIES)
    p.add_argument("--prior", type=Path)
    p.add_argument("--hosted", nargs=2, metavar=("MODEL", "OUT"))
    args = p.parse_args()
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "hosted only")
    if args.hosted:
        model = load_reader(Path(args.hosted[0]))
        require(args.prior and os.environ["SIZE"] in SIZES and model[1] == f"Qwen3-{os.environ['SIZE']}-Q4_K_M",
                "wrong model or missing baseline")
        with Path(args.hosted[1]).open("x") as stream:
            compare(args, model, stream)
    else:
        compare(args, None, None)
