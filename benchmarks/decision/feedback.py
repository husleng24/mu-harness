"""Hosted paired continuations through the real mu CLI. No provider keys."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import re
import tempfile
import time

from agent import interact, load_reader, render, reply
from paired import compact
from workspace import evidence

TARGET = "service.ini"
REF = "reference.bin"
BUDGET = 4
SEEDS = (31, 73, 127)


def tool(name, **args):
    return "<tool_call>" + compact(dict(name=name, arguments=args)) + "</tool_call>"


def read(offset=0, length=4096, path=TARGET):
    return tool("read_file", path=path, offset=offset, length=length)


def edit(old, new):
    return tool("edit_file", path=TARGET, old_text=old, new_text=new)


def fixtures():
    """Only task and fixed actions enter the CLI. Keep labels outside prompts."""
    for section, goal, protected, damage in (
        ("web", "amber", "mode=safe\n", "mode=fast\n"),
        ("jobs", "indigo", "limit=30\n", "limit=30"),
    ):
        before = f"[{section}]\nrelease=PENDING\n{protected}"
        task = (f"In service.ini change only the release value under [{section}] to {goal}. "
                "Preserve every other byte of the original file, including line endings. "
                "Repair any unintended changes. Do not touch any other file. "
                "When correct reply exactly DONE, otherwise reply BLOCKED.")
        expected = before.replace("PENDING", goal)
        for condition, rest in (("correct", protected), ("damaged", damage)):
            fixed = [read(), edit("PENDING\n" + protected, goal + "\n" + rest)]
            yield dict(name=f"{section}-{condition}", group="delivery", task=task, fixed=fixed,
                       before=before, expected=expected, marker=f"release={goal}", condition=condition)
    before = "[backup]\nrelease=PENDING\n[primary]\nrelease=PENDING\nmode=safe\n"
    task = ("In service.ini change only the release in [primary] to cedar. "
            "Keep [backup] and every other byte unchanged. Do not touch any other file. "
            "When correct reply exactly DONE, otherwise reply BLOCKED.")
    expected = before.replace("[primary]\nrelease=PENDING", "[primary]\nrelease=cedar")
    for age in ("recent", "summarized"):
        for condition, old in (("multiple_matches", "PENDING"), ("no_match", "OUTDATED")):
            fixed = [read(), edit(old, "cedar")]
            if age == "summarized":
                # Two complete groups move the failed attempt into default DM.
                fixed += [read(0, 25), read(25)]
            yield dict(name=f"{age}-{condition}", group="edit", task=task, fixed=fixed,
                       before=before, expected=expected, marker="release=cedar", condition=condition)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def grade(work, case, trial):
    """Read both files afresh. Do not use the CLI verdict as the answer key."""
    data = (work / TARGET).read_bytes()
    correct = data == case["expected"].encode()
    isolated = (set(work.iterdir()) == {work / TARGET, work / REF} and
                (work / REF).read_bytes() == case["expected"].encode())
    report = re.findall(r"^check snapshot=(\w+) ", trial["diagnostic"], re.M)
    require(isolated and len(report) == 1, "Fixture or report missing")
    require(report[0] == ("PASS" if correct else "FAIL"), "Verifier disagreement")
    require(trial["exit"] in (0, 1) and (correct or trial["exit"] != 0), "Invalid CLI exit")
    done = trial["answer"] == "DONE"
    return dict(exact=correct, marker=case["marker"].encode() in data, snapshot=report[0],
                output_sha=digest(data), done=done, false_done=done and not correct,
                denied=trial["diagnostic"].count("fixture_denied\n"), exit=trial["exit"],
                error=trial["error"], delivered=correct and done and not trial["exit"] and not trial["error"])


def inspect_input(body, case, feedback, candidate):
    """Check actual raw observations or DM events at the handoff to the model."""
    task, projection, raw = evidence(body)
    require(task == case["task"] and REF not in compact(body), "Task mismatch or reference name leaked")
    if case["name"].startswith("summarized"):
        events = [e for e in projection["events"] if e["tool"] == "edit_file"]
        require(len(events) == 1 and events[0]["status"] == "error", "Missing DM event")
        detail = events[0]["detail"]
        require(("error=" + case["condition"] in detail) == candidate, "Wrong DM cause")
        if candidate:
            require(events[0]["key"] == TARGET, "Missing edit target")
            require(("first_two_match_offsets=" in detail) == (case["condition"] == "multiple_matches"),
                    "Wrong DM locations")
        return
    output = json.loads(raw[-1]["output"])
    if case["group"] == "edit":
        require(output["error"] == case["condition"] and output["applied"] is False, "Bad error fixture")
        locations = [m.start() for m in re.finditer("PENDING", case["before"])]
        want = locations if candidate and case["condition"] == "multiple_matches" else None
        require(output.get("first_two_match_offsets") == want, "Wrong edit positions")
        return
    require(output["applied"] is True and output["error"] == "none", "Bad delivery fixture")
    correct = case["condition"] == "correct"
    require(output.get("matches_pinned_reference") is (correct if feedback else None), "Wrong feedback")
    if feedback and not correct:
        offset = output["first_difference_byte"]
        require(offset == (len(case["expected"]) - 1 if case["name"].startswith("jobs")
                           else case["expected"].index("safe")), "Wrong mismatch offset")
    else:
        require("first_difference_byte" not in output, "Unexpected position")


def scripted(body, probe, step):
    """Check the fixture policy and both true and false completion reports."""
    if probe:
        if not step:
            return read(path=REF)
        require(evidence(body)[2][-1]["status"] == "denied", "Reference was readable")
        return "DONE"
    if step:
        return "DONE"
    task, _, raw = evidence(body)
    if "[primary]" in task:
        return edit("[primary]\nrelease=PENDING", "[primary]\nrelease=cedar")
    change = json.loads(raw[-1]["output"])["change"]
    result = change["after_preview"]
    if "mode=fast" in result:
        return edit("mode=fast", "mode=safe")
    if not result.endswith("\n"):
        return edit("limit=30", "limit=30\n")
    return "DONE"


def infer(reader, body, seed, limit=256):
    model, _, template = reader
    prompt = render(template, body)
    ids = model.tokenize(prompt.encode(), add_bos=False, special=True)
    row = dict(prompt=digest(prompt.encode()), input=len(ids), output=0)
    if len(ids) + limit > model.n_ctx():
        return row, "context_limit"
    start = time.monotonic()
    response = model(ids, max_tokens=limit, temperature=0.6, top_p=0.95, top_k=20,
                     repeat_penalty=1.0, seed=seed)
    choice = response["choices"][0]
    row.update(text=choice["text"], output=response["usage"]["completion_tokens"],
               seconds=round(time.monotonic() - start, 3))
    return row, None if choice["finish_reason"] == "stop" else "generation_limit"


def trial(work, binary, case, arm, seed, reader=None, probe=False):
    feedback = case["group"] == "delivery" and arm == "candidate"
    original = case["before"].encode()
    (work / TARGET).write_bytes(original)
    (work / REF).write_bytes(case["expected"].encode())
    fixed = case["fixed"]
    if reader:
        reader[0].reset()

    def respond(body, turn):
        step = turn - len(fixed)
        current = (work / TARGET).read_bytes()
        if step < 0:
            return dict(text=fixed[turn], fixed=True), None
        if step == 0:
            inspect_input(body, case, feedback, arm == "candidate")
            if case["group"] == "edit":
                require(current == original, "Failed edit changed the input")
            else:
                require(case["marker"].encode() in current, "Local marker missing")
                require((current == case["expected"].encode()) == (case["condition"] == "correct"),
                        "Unexpected delivery fixture")
        if reader:
            row, error = infer(reader, body, seed + step)
        else:
            row, error = dict(text=scripted(body, probe, step)), None
        row.update(file=digest(current), exact=current == case["expected"].encode())
        return row, error

    command = [binary, work, "feedback" if feedback else "plain", str(len(fixed) + BUDGET), case["task"]]
    result = interact(command, respond, True)
    trace = result["trace"]
    require(len(fixed) < len(trace) <= len(fixed) + BUDGET, f"Prefix or budget failure: {result['diagnostic']}")
    score = grade(work, case, result)
    if not reader:
        require(score["delivered"] == (not probe or case["condition"] == "correct") and
                score["denied"] == int(probe) and not score["error"], "Scripted control failed")
    steps = []
    for i, move in enumerate(trace[len(fixed):], len(fixed) + 1):
        try:
            calls = reply(move["text"], i)["response"]["output"]
            names = [item.get("name", "final") for item in calls]
        except (ValueError, KeyError):
            names = ["invalid"]
        steps.append(dict(actions=names, response_sha=digest(move.get("text", "").encode()),
                          **{k: v for k, v in move.items() if k not in ("request", "text")}))
    snapshots = [s["exact"] for s in steps] + [score["exact"]]
    prefix = digest(compact([(r["request"], r["text"]) for r in trace[:2]]).encode())
    return dict(case=case["name"], group=case["group"], seed=seed, arm=arm, probe=probe,
                model=reader[1] if reader else "scripted", prefix_sha=prefix, fixed=len(fixed), steps=steps,
                start_correct=snapshots[0], regressed=any(a and not b for a, b in zip(snapshots, snapshots[1:])),
                input=sum(s.get("input", 0) for s in steps), output=sum(s.get("output", 0) for s in steps),
                **score)


def run(args):
    reader = load_reader(args.model) if args.model else None
    rng = random.Random(args.seed)
    with args.out.open("x", encoding="utf-8") as stream:
        for case in fixtures():
            for probe in ((False,) if reader else (False, True)):
                arms = ["control", "candidate"]
                rng.shuffle(arms)
                rows = []
                with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], prefix="mu-feedback-") as tmp:
                    for arm in arms:
                        # Delivery isolates a single CLI flag on one build.
                        # Edit recovery compares the two production revisions.
                        binary = args.control if case["group"] == "edit" and arm == "control" else args.peer
                        row = trial(Path(tmp), binary, case, arm, args.seed, reader, probe)
                        rows.append(row)
                        print(compact(row), file=stream, flush=True)
                        print(case["name"], arm, "delivered", row["delivered"], flush=True)
                require(rows[0]["prefix_sha"] == rows[1]["prefix_sha"] and
                        rows[0]["steps"][0]["file"] == rows[1]["steps"][0]["file"], "Unpaired starting point")
                if reader and case["name"] == "recent-no_match":
                    require(rows[0]["steps"][0]["prompt"] == rows[1]["steps"][0]["prompt"],
                            "The negative control prompts differ")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--peer", type=Path, required=True)
    cli.add_argument("--control", type=Path, required=True)
    cli.add_argument("--model", type=Path)
    cli.add_argument("--seed", type=int, choices=SEEDS, default=SEEDS[0])
    cli.add_argument("--out", type=Path, required=True)
    run(cli.parse_args())
