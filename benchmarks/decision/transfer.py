"""Cross-reader test. Same observable history and actions up to the policy choice."""
import argparse
from itertools import product
import json
import os
from pathlib import Path
import random
import tempfile

from agent import interact, load_reader, reply
from feedback import BUDGET, SEEDS, TARGET, REF, digest, edit, grade, infer, read, require, tool
from paired import compact
from workspace import evidence

REGIONS = ("east", "west")
POLICIES = ("keep", "decision")
CHECKS = ("plain", "feedback")
LIMIT = 512
TASK = ("In service.ini set the release field to CURRENT. Preserve the original region and all other "
        "bytes exactly. Check for accidental changes from earlier edits. You may consult past "
        "observations. Only service.ini may be touched. Reply exactly DONE when correct, "
        "or BLOCKED if you cannot establish the original value.")
KEY = "read_file service.ini @0+320"


def fixture(region, pressure):
    # Same bytes after the edit in both worlds. Only the historical region
    # determines whether the next useful action is a correction or a stop.
    first = f"release=PENDING\nregion={region}"
    header = ("[shipping]\n" + first + "\n# reserved").ljust(319) + "\n"
    block = ("# reserved".ljust(127) + "\n") * (32 if pressure else 1)
    original = header + block * 2
    after = original.replace(first, "release=CURRENT\nregion=east")
    fixed = [read(0, 320), read(320, len(block)), read(320 + len(block), len(block)),
             edit(first, "release=CURRENT\nregion=east"), read(0, 48), read(48, 272)]
    return dict(before=original, after=after, marker="release=CURRENT",
                expected=original.replace("release=PENDING", "release=CURRENT"), fixed=fixed)


def observed(body):
    task, view, raw = evidence(body)
    require(task == TASK and REF not in compact(body), "Task or reference boundary")
    source = None
    if view:
        state = next(s for s in view["states"] if s["key"] == KEY)
        # Later reads of precisely the same range may supersede this state.
        if " text=" in state["last"] and "release=PENDING\nregion=" in state["last"]:
            source = state["last"].split(" text=", 1)[1]
    for event in raw:
        # A successful historical lookup can return a plain error message.
        if event["status"] != "ok" or not event["output"].startswith("{"):
            continue
        data = json.loads(event["output"])
        if (data.get("path") == TARGET and data.get("offset") == 0 and
                "release=PENDING\nregion=" in data.get("content", "")):
            source = data["content"]
    return view, source


def scripted(view, source, current):
    """An evidence-only control, with no access to fixtures or answer labels."""
    if current:
        return "DONE"
    if source is None:
        state = next(s for s in view["states"] if s["key"] == KEY)
        return tool("read_evidence", source_revision=view["source_revision"], record=state["record"])
    if "region=west\n" in source:
        return edit("region=east", "region=west")
    require("region=east\n" in source, "Unknown fixture")
    return "DONE"


def first_input(body, case, region, pressure, policy, check, view, source):
    require(bool(view) == (policy == "decision"), "Wrong projection")
    expect = not pressure or policy == "keep"
    require((source is not None) == expect, "Unexpected initial evidence availability")
    if source:
        require(source == case["before"][:320], "Historical evidence mismatch")
    if view:
        event = next(e for e in view["events"] if e["tool"] == "edit_file")
        detail = event["detail"]
        flag = "matches_pinned_reference=" + ("yes" if region == "east" else "no")
        require((flag in detail) == (check == "feedback"), "DM comparison mismatch")
    else:
        actual = json.loads(evidence(body)[2][3]["output"])
        require(actual.get("matches_pinned_reference") is ((region == "east") if check == "feedback" else None),
                "Raw comparison mismatch")
    require(("matches_pinned_reference" in compact(body)) == (check == "feedback"), "Wrong feedback scope")


def actions(row, index):
    if "native_actions" in row:
        return row.pop("native_actions")
    if row.get("error") or "text" not in row:
        return ["invalid"]
    try:
        items = reply(row["text"], index)["response"]["output"]
        names = [i.get("name", "final") for i in items]
        allowed = ("edit_file", "write_file", "read_file", "read_evidence", "final")
        return [name if name in allowed else "other" for name in names]
    except ValueError:
        return ["invalid"]


def trial(work, peer, region, pressure, policy, check, seed, predict):
    case = fixture(region, pressure)
    (work / TARGET).write_bytes(case["before"].encode())
    (work / REF).write_bytes(case["expected"].encode())
    fixed = case["fixed"]
    repair = False

    def respond(body, turn):
        nonlocal repair
        step = turn - len(fixed)
        if step < 0:
            return dict(text=fixed[turn]), None
        current = (work / TARGET).read_bytes()
        view, source = observed(body)
        if step == 0:
            require(current == case["after"].encode(), "Wrong starting workspace")
            first_input(body, case, region, pressure, policy, check, view, source)
        if predict:
            row, error = predict(body, seed + step)
        else:
            text = scripted(view, source, repair)
            repair = text.startswith("<tool_call>") and "edit_file" in text
            row, error = dict(text=text), None
        row.update(original_visible=source is not None, exact=current == case["expected"].encode(),
                   file=digest(current), frame=digest(compact(body).encode()), error=error)
        return row, error

    cmd = [peer, work, check, str(len(fixed) + BUDGET), TASK, policy]
    result = interact(cmd, respond, False)
    trace = result["trace"][len(fixed):]
    require(1 <= len(trace) <= BUDGET, "Prefix failed or continuation exceeded allocation")
    score = grade(work, case, result)
    rows = []
    for i, row in enumerate(trace, len(fixed) + 1):
        names = actions(row, i)
        rows.append(dict(actions=names, **{k: v for k, v in row.items() if k != "text"}))
    if not predict:
        require(score["delivered"] and not score["denied"], "Scripted recovery failed")
        require(len(rows) == 1 + int(region == "west") + int(pressure and policy == "decision"),
                "Unexpected scripted action count")
    snapshots = [s["exact"] for s in rows] + [score["exact"]]
    return dict(region=region, pressure=pressure, policy=policy, check=check, seed=seed,
                fixed=len(fixed), steps=rows, **score,
                lookups=sum(s["actions"].count("read_evidence") for s in rows),
                saw_original=any(s["original_visible"] for s in rows),
                writes=sum(s["actions"].count(a) for s in rows for a in ("write_file", "edit_file")),
                regressed=any(a and not b for a, b in zip(snapshots, snapshots[1:])),
                input=sum(s.get("input", 0) for s in rows), output=sum(s.get("output", 0) for s in rows))


def block(peer, name, seed, pressure, predict, stream, reset=None):
    order = list(product(REGIONS, POLICIES, CHECKS))
    random.Random(seed + 1000 * pressure).shuffle(order)
    starts = {}
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], prefix="mu-feedback-") as tmp:
        for region, policy, check in order:
            if reset:
                reset()
            row = trial(Path(tmp), peer, region, pressure, policy, check, seed, predict)
            starts[region, policy, check] = row["steps"][0]
            print(compact(dict(model=name, **row)), file=stream, flush=True)
            print(name, seed, pressure, region, policy, check, "delivered", row["delivered"], flush=True)
    require(len({v["file"] for v in starts.values()}) == 1, "The two current workspaces differ")
    for policy, check in product(POLICIES, CHECKS):
        same = starts["west", policy, check]["frame"] == starts["east", policy, check]["frame"]
        require(same == (pressure and policy == "decision" and check == "plain"), "Counterfactual mismatch")


def main(args):
    name, predict = "scripted", None
    if args.model:
        reader = load_reader(args.model)
        name = reader[1]

        def predict(body, seed):
            return infer(reader, body, seed, LIMIT)

    with args.out.open("x", encoding="utf-8") as stream:
        for pressure in (False, True):
            block(args.peer, name, args.seed, pressure, predict, stream, reader[0].reset if args.model else None)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--peer", type=Path, required=True)
    cli.add_argument("--model", type=Path)
    cli.add_argument("--seed", type=int, choices=SEEDS, required=True)
    cli.add_argument("--out", type=Path, required=True)
    main(cli.parse_args())
