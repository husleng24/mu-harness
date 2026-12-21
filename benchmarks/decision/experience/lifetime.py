"""Test hint lifetime, output instructions and a one-time task reminder at a matched read."""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path

from agent import load_reader, render
from paired import compact
from .audit import SIZES, independent_score, read_records
from .cases import DEFAULT_ARMS, DESIGNS, SEEDS, case
from .trial import digest, require, run, with_examples

BLOCKS = 6
REMINDERS = ("metadata", "goal")


def prefix(row):
    """Use one independent action batch, or the first complete read of the visible hint."""
    steps = row["steps"]
    if row["arm"] == "cold":
        return steps[:1]
    hint, = steps[0]["initial"]["knowledge"]
    for i, step in enumerate(steps):
        for call, result in zip(step["calls"], step["results"]):
            if (call["name"] == "read_file" and call["arguments"].get("path") == hint["candidate_path"]
                    and result["status"] == "ok" and result["whole"]):
                require(i+1 < len(steps), "missing request after published read")
                return steps[:i+1]
    return steps


def variants(seed, arm):
    if arm == "cold":
        require(seed == SEEDS[0], "unexpected timing seed")
        return DEFAULT_ARMS
    if seed == SEEDS[0] and arm == "experience":
        return ("retained", "removed", "format", *REMINDERS)
    return ("retained", "removed")


def without_hint(body):
    shown = deepcopy(body)
    request = shown["input"][1]
    user = json.loads(request["content"])
    hint, = user.pop("knowledge")
    require(hint["kind"] == "experience" and hint["verified"] is False, "unexpected attachment")
    request["content"] = compact(user)
    return shown


def branch(earlier, variant, template=None):
    """Execute identical past actions, then generate a completely fresh continuation."""
    def apply(body, turn):
        if variant in ("experience", "stale") and turn != 1:
            body = without_hint(body)
        if turn < len(earlier):
            prior = earlier[turn]
            require(digest(body) == prior["frame"], "different CLI request before intervention")
            if template is not None:
                require(digest(render(template, body)) == prior["prompt"], "different model prompt")
            return body, prior
        if variant in DEFAULT_ARMS or variant == "retained":
            return body, None
        if variant in REMINDERS:
            if turn != len(earlier):
                return body, None
            # Keep the existing cue and the whole action history. The
            # last user message borrows only from the original task.
            initial = json.loads(body["input"][1]["content"])
            require(initial["workspace_rules"] is None and initial["task"] and
                    set(initial) == {"task", "workspace_rules", "knowledge"}, "unexpected reminder source")
            extra = dict(workspace_rules=None)
            if variant == "goal":
                extra["task"] = initial["task"]
            msg = dict(role="user", content=compact(extra))
            return dict(body, input=body["input"] + [msg]), None
        if variant == "format":
            shown = deepcopy(body)
            policy = shown["input"][0]
            guidance = " a concise final answer distinguishing actual changes, actual verification and unverified work."
            old = "Give" + guidance
            new = "Follow the user's explicit final answer format exactly. Otherwise, give" + guidance
            require(policy["role"] == "developer" and policy["content"].count(old) == 1, "unexpected policy")
            policy["content"] = policy["content"].replace(old, new)
            return shown, None
        require(variant == "removed", "unknown intervention")
        return without_hint(body), None
    return apply


def compare(args, reader, previous, task, work, stores, out):
    for block, seed in enumerate(SEEDS):
        for arm in (DEFAULT_ARMS if block == 0 else ("experience", "stale")):
            original = previous[args.size, task.key, seed, arm]
            earlier = prefix(original)
            row = dict(case=task.key, seed=seed, arm=arm, model=reader[1], reused=len(earlier),
                       revision=os.environ["GITHUB_SHA"], original=digest(original))
            if len(earlier) < len(original["steps"]):
                conditions = variants(seed, arm)
                # Leave the previously specified rotation intact. Append
                # the supplemental pair in alternating order.
                order = tuple(v for v in conditions if v not in REMINDERS)
                offset = task.index+block+(task.side == "A")+(arm == "stale")
                start = offset % len(order)
                order = order[start:] + order[:start]
                if "goal" in conditions:
                    order += REMINDERS if offset % 2 else REMINDERS[::-1]
                for variant in order:
                    hook = branch(earlier, variant, reader[2])
                    use = variant if arm == "cold" else arm
                    result = run(args.bin, work, stores, task, use, seed, reader=reader, intervention=hook)
                    require(result["steps"][:len(earlier)] == earlier, "observed history diverged")
                    independent_score(task, result)
                    check = run(args.bin, work, stores, task, use, seed, replay=result, intervention=hook)
                    require(check == result, "continuation replay failed")
                    row[variant] = result
                i = len(earlier)
                baseline = row["cold" if arm == "cold" else "retained"]["steps"][i]
                require(baseline["frame"] == original["steps"][i]["frame"] and
                        baseline["prompt"] == original["steps"][i]["prompt"], "changed control")
                require(len({row[k]["steps"][i]["prompt"] for k in order}) == len(order), "missing contrast")
            print(json.dumps(row), file=out, flush=True)
            print(task.key, seed, arm, len(earlier), "retained" in row, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bin", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("original", type=Path)
    parser.add_argument("size", choices=SIZES)
    parser.add_argument("block", type=int, choices=range(1, BLOCKS+1))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "hosted only")
    _, previous = read_records(args.original)
    reader = load_reader(args.model)
    require(reader[1] == f"Qwen3-{args.size}-Q4_K_M", "wrong model")
    with args.output.open("x") as out:
        for index in range(args.block, len(DESIGNS)+1, BLOCKS):
            for side in "AB":
                task = case(index, side)
                with_examples(args.bin, task, lambda work, stores:
                              compare(args, reader, previous, task, work, stores, out))


if __name__ == "__main__":
    main()
