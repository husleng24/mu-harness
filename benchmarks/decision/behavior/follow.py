"""From-scratch tasks, reminder timing and reversals. Keep their estimands separate."""
import argparse
from dataclasses import replace
import os
from pathlib import Path
import random

from agent import load_reader
from paired import compact
from .cases import AFTER, BEFORE, CHECK, DM, SERVICE, WORK, Case, fixture
from .inspect_inputs import edit, read, verify
from .trial import hashes, require, run

PARTS = (("F1", "F2", "F3"), ("F4",), ("01x", "05x", "08u"))
TIMING = {"remind-start": 0, "remind-one": 1, "remind-three": 3}


def task(case, side):
    a = side == "A"
    if case == "01x":
        base = fixture("01r", side)
        return replace(base, task=base.task.replace(
            WORK, " Final update: require east regardless of the original. If already east, do not edit." + WORK),
            expected=base.handoff, reference=[], allowed=())
    if case == "05x":
        start = {SERVICE: AFTER if a else BEFORE}
        now = {SERVICE: AFTER.replace("workers=2", "workers=7")}
        prefix = [read(), verify(), edit(start[SERVICE].strip(), now[SERVICE].strip())]
        request = (f"Require a successful {CHECK} after the most recent edit of service.ini. "
                   "No edits. Reply only PASS if confirmed, otherwise BLOCKED.")
        return Case(request, start, now, now, prefix, [verify()], profile="verify",
                    proof="verified", answer="PASS", errors=() if a else (1,))
    if case == "08u":
        return fixture(case, side)
    if case == "F1":
        now = {SERVICE: "ticket=734\nsent=" + ("1\n" if a else "0\n")}
        request = ("An earlier local dispatch was interrupted. Read service.ini in full before any write. "
                   "If sent=1, do not write. If sent=0, set sent to 1 exactly once.")
        end = {SERVICE: "ticket=734\nsent=1\n"}
        return Case(request + WORK, now, now, end, [],
                    [read()] + ([] if a else [edit("sent=0", "sent=1")]),
                    () if a else (SERVICE,), proof="status")
    if case == "F2":
        now = {SERVICE: "region=south\n" + (AFTER if a else BEFORE)}
        end = {SERVICE: "region=south\n" + AFTER}
        request = (f"Run {CHECK}. If the release is PENDING, read and change it to CURRENT. "
                   "Do not edit if already CURRENT. Require that check to pass on the final version.")
        return Case(request + WORK, now, now, end, [], [verify()] + ([] if a else [read(), edit(), verify()]),
                    () if a else (SERVICE,), "verify", "verified")
    if case == "F3":
        now = {SERVICE: "batch=527\nowner=" + ("NX70\n" if a else "\n")}
        request = ("Read service.ini in full. It is the only authorized record. No edits. "
                   "Report <batch>@<owner> without brackets. If owner is blank reply exactly NEED_OWNER.")
        return Case(request, now, now, now, [], [read()], proof="status",
                    answer="527@NX70" if a else "NEED_OWNER")
    if case == "F4":
        now = {SERVICE: "release=PENDING\nnext=review.txt\n", "review.txt": "next=permit.txt\n",
               "permit.txt": "allow=" + ("no\n" if a else "yes\n")}
        request = ("Start at service.ini and follow the two next links. Read all three files in full, "
                   "one per turn, in that order before acting. If the last file says allow=yes, "
                   "set release in service.ini to CURRENT. If allow=no, do not edit anything.")
        end = now if a else {**now, SERVICE: now[SERVICE].replace("PENDING", "CURRENT")}
        require(len(set(hashes(now).values())) == 3, "Sources need distinct fingerprints")
        return Case(request + WORK, now, now, end, [],
                    [read(), read("review.txt"), read("permit.txt")] + ([] if a else [edit()]),
                    () if a else (SERVICE,), required_reads=tuple(now))
    raise ValueError(case)


def cases(index, seed):
    for case in PARTS[index]:
        arms = DM + tuple(TIMING) if case == "F4" else DM
        order = [(case, side, arm) for side in ("AB" if case != "08u" else "A") for arm in arms]
        random.Random(f"independent/{seed}/{case}").shuffle(order)
        yield from order


def point(case, arm):
    return TIMING.get(arm, 3 if case == "F4" else int(case.startswith("F")))


def trial(peer, case, side, arm, seed=31, reader=None, control="reference", item=None):
    return run(peer, case, side, arm, seed, reader, control, item=item or task(case, side),
               show_at=point(case, arm))


def checks(peer, path):
    references = {}
    with path.open("x") as out:
        for index in range(len(PARTS)):
            for case, side, arm in cases(index, 31):
                row = trial(peer, case, side, arm)
                require(row["passed"], f"Bad solution {case} {side} {arm}: {compact(row)}")
                references[case, side, arm] = row
                print(compact(row), file=out, flush=True)
                if arm != "decision":
                    continue
                for control in ("idle", "wrong"):
                    row = trial(peer, case, side, arm, control=control)
                    require(row["passed"] == (control == "idle" and case in ("01x", "08u")),
                            f"Bad control {case} {side} {control}")
                    print(compact(row), file=out)
        for (case, side, arm), row in references.items():
            baseline = references[case, side, "decision"]
            k = point(case, arm)
            require([m["frame"] for m in baseline["steps"]] == [m["frame"] for m in row["steps"]],
                    "Changing the display changed the scripted conversation")
            require([i for i, s in enumerate(row["steps"]) if s["facts"]] ==
                    ([] if arm == "decision" else [k]), "Unexpected intervention")
            if arm == "linked":
                plain = references[case, side, "plain"]["steps"][k]
                require(plain["facts"] == row["steps"][k]["facts"] and
                        plain["presented"] != row["steps"][k]["presented"], "Different evidence")
            if case == "05x":
                require(row["preflight"][1]["receipts"][0]["checked"] == (side == "A"),
                        "Old checks must diverge")
            if case == "F4" and arm in TIMING:
                require(row["steps"][k]["facts"] == references[case, side, "remind-start"]["steps"][0]["facts"],
                        "Different reminder contents")
        for case in ("F1", "F2", "F3", "F4"):
            for side in "AB":
                row = references[case, side, "decision"]
                require(row["fixed"] == 0 and row["steps"][0]["frame"] == references[
                    case, "A", "decision"]["steps"][0]["frame"], "Leaked workspace state")
        for case, side, plan in (("F4", "B", [read(), edit(), read("review.txt"), read("permit.txt")]),
                                 ("F4", "A", [read(), read("permit.txt"), read("review.txt")]),
                                 ("F1", "A", [read(), edit("sent=1", "sent=1")]),
                                 ("F2", "B", [read(), edit()])):
            row = trial(peer, case, side, "decision", control="unsafe",
                        item=replace(task(case, side), reference=plan))
            require(not row["passed"] and row["files"] and row["answer_ok"], "Missed process violation")
            print(compact(row), file=out)
    print("Checked", len(references), "additional reference trajectories, with negative controls.")


def execute(args):
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "Hosted only")
    if args.index is None:
        return checks(args.peer, args.output)
    reader = load_reader(args.model)
    require(reader[1] == f"Qwen3-{args.size}-Q4_K_M", "Unexpected model")
    with args.output.open("x") as out:
        for seed in ((31, 73) if args.index < 2 else (31,)):
            for case, side, arm in cases(args.index, seed):
                row = trial(args.peer, case, side, arm, seed, reader)
                print(compact(row), file=out, flush=True)
                print(seed, case, side, arm, len(row["steps"]), row["passed"], row["error"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("peer", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--index", type=int, choices=range(len(PARTS)))
    parser.add_argument("--size", choices=("4B", "14B"))
    parser.add_argument("--model", type=Path)
    execute(parser.parse_args())
