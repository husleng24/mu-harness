"""Fork only after a complete read of the observed candidate, whether current or obsolete."""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path

from agent import load_reader, render
from paired import compact
from .audit import SIZES, independent_score, read_records
from .cases import DESIGNS, SEEDS, case
from .trial import digest, require, run, with_examples


def prefix(row):
    """Only the untrusted hint and matching published receipts determine the boundary."""
    steps = row["steps"]
    hint, = steps[0]["initial"]["knowledge"]
    for i, step in enumerate(steps):
        for call, result in zip(step["calls"], step["results"]):
            if (call["name"] == "read_file" and call["arguments"].get("path") == hint["candidate_path"]
                    and result["status"] == "ok" and result["whole"]):
                require(i+1 < len(steps), "missing request after published read")
                return steps[:i+1]
    return steps


def variants(seed, arm):
    if seed == SEEDS[0] and arm == "experience":
        return ("retained", "removed", "format")
    return ("retained", "removed")


def branch(earlier, variant, template=None):
    """Execute identical past actions, then generate a completely fresh continuation."""
    def apply(body, turn):
        if turn < len(earlier):
            prior = earlier[turn]
            require(digest(body) == prior["frame"], "different CLI request before intervention")
            if template is not None:
                require(digest(render(template, body)) == prior["prompt"], "different model prompt")
            return body, prior
        if variant == "retained":
            return body, None
        shown = deepcopy(body)
        if variant == "format":
            policy = shown["input"][0]
            guidance = " a concise final answer distinguishing actual changes, actual verification and unverified work."
            old = "Give" + guidance
            new = "Follow the user's explicit final answer format exactly. Otherwise, give" + guidance
            require(policy["role"] == "developer" and policy["content"].count(old) == 1, "unexpected policy")
            policy["content"] = policy["content"].replace(old, new)
            return shown, None
        require(variant == "removed", "unknown intervention")
        request = shown["input"][1]
        user = json.loads(request["content"])
        require(user.pop("knowledge") == earlier[0]["initial"]["knowledge"], "unexpected attachment")
        request["content"] = compact(user)
        return shown, None
    return apply


def compare(args, reader, previous, task, work, stores, out):
    for block, seed in enumerate(SEEDS):
        for arm in ("experience", "stale"):
            original = previous[args.size, task.key, seed, arm]
            earlier = prefix(original)
            row = dict(case=task.key, seed=seed, arm=arm, model=reader[1], reused=len(earlier),
                       revision=os.environ["GITHUB_SHA"], original=digest(original))
            if len(earlier) < len(original["steps"]):
                order = variants(seed, arm)
                start = (task.index+block+(task.side == "A")+(arm == "stale")) % len(order)
                order = order[start:] + order[:start]
                for variant in order:
                    hook = branch(earlier, variant, reader[2])
                    result = run(args.bin, work, stores, task, arm, seed, reader=reader, intervention=hook)
                    require(result["steps"][:len(earlier)] == earlier, "observed history diverged")
                    independent_score(task, result)
                    check = run(args.bin, work, stores, task, arm, seed, replay=result, intervention=hook)
                    require(check == result, "continuation replay failed")
                    row[variant] = result
                i = len(earlier)
                a, b = (row[k]["steps"][i] for k in ("retained", "removed"))
                require(a["frame"] == original["steps"][i]["frame"] and
                        a["prompt"] == original["steps"][i]["prompt"] != b["prompt"], "no contrast")
                if "format" in row:
                    require(row["format"]["steps"][i]["prompt"] not in (a["prompt"], b["prompt"]),
                            "format intervention missing")
            print(json.dumps(row), file=out, flush=True)
            print(task.key, seed, arm, len(earlier), "retained" in row, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bin", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("original", type=Path)
    parser.add_argument("size", choices=SIZES)
    parser.add_argument("block", type=int, choices=range(1, 5))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "hosted only")
    _, previous = read_records(args.original)
    reader = load_reader(args.model)
    require(reader[1] == f"Qwen3-{args.size}-Q4_K_M", "wrong model")
    with args.output.open("x") as out:
        for index in range(args.block, len(DESIGNS)+1, 4):
            for side in "AB":
                task = case(index, side)
                with_examples(args.bin, task, lambda work, stores:
                              compare(args, reader, previous, task, work, stores, out))


if __name__ == "__main__":
    main()
