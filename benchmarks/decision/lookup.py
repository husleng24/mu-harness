"""Separately vary history projection and the advertised lookup schema. CPU only."""
import argparse
from itertools import product
import json
import os
from pathlib import Path
import random
import tempfile

from agent import load_reader, reply
from feedback import SEEDS, digest, infer, require
from paired import compact
from transfer import KEY, LIMIT, REGIONS, observed, scripted, trial


def lookup_args(row, view):
    """Classify a proposal using the current projection, before execution."""
    try:
        calls = reply(row["text"], 1)["response"]["output"] if not row.get("error") else []
    except ValueError:
        return []
    categories = []
    for call in calls:
        if call.get("name") != "read_evidence":
            continue
        args = json.loads(call["arguments"])
        if not view:
            label = "no_projection"
        elif args.get("source_revision") != view["source_revision"]:
            label = "other_revision"
        else:
            rows = view["states"] + view["events"]
            source = next((r for r in rows if r.get("record") == args.get("record")), None)
            label = ("unlisted" if source is None else
                     "header_range" if source.get("key") == KEY else "another_record")
        categories.append(label)
    return categories


def main(args):
    reader = load_reader(args.model) if args.model else None
    name = reader[1] if reader else "scripted"
    # A full history has no named DM references. The production host already
    # hides its summary-only tool, so never advertise a fourth unusable arm.
    arms = (("decision", True), ("decision", False), ("raw", False))
    order = [(region, policy, listed) for region, (policy, listed) in product(REGIONS, arms)]
    random.Random(args.seed).shuffle(order)
    starts = {}
    with args.out.open("x", encoding="utf-8") as stream, \
            tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], prefix="mu-feedback-") as tmp:
        for region, policy, listed in order:
            if reader:
                reader[0].reset()

            def predict(body, seed):
                view, source = observed(body)
                require(bool(view) == (policy == "decision"), "Unexpected projection")
                if seed == args.seed:
                    require(source and f"region={region}\n" in source, "Original not visible")
                # Change only the list passed to the chat template. The DM
                # policy text, backend, approval and parsing remain identical.
                reduced = [t for t in body["tools"] if t["name"] != "read_evidence"]
                require(len(reduced) + int(bool(view)) == len(body["tools"]), "Wrong lookup exposure")
                shown = body if listed else dict(body, tools=reduced)
                if reader:
                    result, error = infer(reader, shown, seed, LIMIT)
                else:
                    result, error = dict(text=scripted(view, source, seed != args.seed)), None
                result["presented"] = digest(compact(shown).encode())
                result["lookup_args"] = [] if error else lookup_args(result, view)
                return result, error

            row = trial(Path(tmp), args.peer, region, False, policy, "plain", args.seed, predict)
            require(sum(len(s["lookup_args"]) for s in row["steps"]) == row["lookups"], "Uncounted call")
            if not reader:
                require(row["delivered"] and len(row["steps"]) == 1 + int(region == "west"),
                        "Scripted control failed")
            starts[region, policy, listed] = row["steps"][0]
            print(compact(dict(model=name, listed=listed, **row)), file=stream, flush=True)
            print(name, args.seed, policy, listed, region, "delivered", row["delivered"], flush=True)
    require(len({v["file"] for v in starts.values()}) == 1, "Different current files")
    require(len({v["presented"] for v in starts.values()}) == len(order), "Conditions collapsed")
    for region in REGIONS:
        a, b = (starts[region, "decision", listed] for listed in (True, False))
        require(a["frame"] == b["frame"] == a["presented"], "Different handoff between arms")
        raw = starts[region, "raw", False]
        require(raw["frame"] == raw["presented"], "Full-history tools changed")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--peer", type=Path, required=True)
    cli.add_argument("--model", type=Path)
    cli.add_argument("--seed", type=int, choices=SEEDS, required=True)
    cli.add_argument("--out", type=Path, required=True)
    main(cli.parse_args())
