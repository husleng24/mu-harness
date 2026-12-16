"""Run paired file tasks against the two CLIs or verify captured model responses."""
import argparse
import json
from pathlib import Path
import tempfile

from agent import execute, load_reader, replay
from paired import compact
from repository import digest, prepare_files, propose


def parser(description):
    p = argparse.ArgumentParser(description=description)
    for key in ("before", "after", "output"):
        p.add_argument(key, type=Path)
    p.add_argument("--parts", type=int, default=1)
    p.add_argument("--part", type=int, default=0)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--model", type=Path)
    group.add_argument("--replay", type=Path, nargs="+")
    return p


def recordings(paths, cases, arms, transformed):
    """Do not inherit a presentation or a scripted prefix from a saved trial."""
    saved = {}
    for path in paths:
        with path.open(encoding="utf-8") as f:
            for row in map(json.loads, f):
                key = row["id"], row.get("condition"), row["arm"]
                if key in saved:
                    raise ValueError(("Duplicate trial", key))
                if any(("shown" in step) != transformed for step in row["trace"]):
                    raise ValueError(("Wrong reader presentation", key))
                saved[key] = row
    for case in cases:
        fixed = case.get("fixed", ())
        for arm in arms:
            key = case["id"], case.get("condition"), arm
            if key not in saved or len(saved[key]["trace"]) <= len(fixed):
                raise ValueError(("Missing trial or decision", key))
            for i, step in enumerate(saved[key]["trace"]):
                if (step.get("fixed", False) is not (i < len(fixed)) or
                        i < len(fixed) and step["text"] != propose("read_file", fixed[i])):
                    raise ValueError(("Unexpected scripted response", key, i))
    if len(saved) != len(cases)*len(arms):
        raise ValueError("Unexpected trial set")
    name, = {row["reader"] for row in saved.values()}
    return name, saved


def run(args, cases, arms, budget, grade, *, present=None, check_inputs=None):
    """Each arm gets the same files in a new workspace. Alternate arm order within pairs."""
    cases = list(cases)
    if not 0 <= args.part < args.parts <= len({c["id"] for c in cases}) or (args.replay and args.parts != 1):
        raise ValueError("Invalid shards")
    if args.model:
        model, name, template = load_reader(args.model)
    else:
        name, saved = recordings(args.replay, cases, arms, present is not None)
    results = []
    with args.output.open("x", encoding="utf-8") as out:
        for case in cases:
            if case["id"] % args.parts != args.part:
                continue
            inputs, paired = {}, []
            for arm in arms if case["id"] % 2 else reversed(arms):
                peer = args.before if arm == "before" else args.after
                mode = {"before": "default", "after": "default", "three": "decision", "keep": "keep"}[arm]
                with tempfile.TemporaryDirectory() as work:
                    prepare_files(work, case)
                    if args.model:
                        row = execute(peer, work, mode, model, template, task=case["task"], capture=True,
                                      fixed_reads=case.get("fixed", ()), requests=budget, present=present,
                                      keep_groups=3 if arm == "three" else None)
                    else:
                        command = [peer, work, mode, case["task"], str(budget)]
                        if arm == "three":
                            command.append("3")
                        prior = saved[case["id"], case.get("condition"), arm]
                        row = replay(command, prior)
                row["id"] = case["id"]
                if "condition" in case:
                    row["condition"] = case["condition"]
                row.update(arm=arm, reader=name)
                for key in ("control", "case_hash"):
                    if key in case:
                        row[key] = case[key]
                row["metrics"] = grade(case, row)
                inputs[arm] = [step["request"] for step in row["trace"]]
                for step in row["trace"]:
                    original = step.pop("request")
                    step["wire"] = digest(original.encode())
                    if present:
                        step["shown"] = digest(compact(present(json.loads(original))).encode())
                if args.replay and row != prior:
                    raise ValueError(("Reproduction failed", arm, case["id"]))
                paired.append(row)
            if check_inputs:
                check_inputs(inputs)
            results.extend(paired)
            for row in paired:
                print(compact(row), file=out, flush=True)
    return results
