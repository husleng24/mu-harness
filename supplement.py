"""Hosted reproduction of supplementary grades from recorded actions, without inference."""
import gzip
import json
from pathlib import Path
import sys

sys.path.insert(0, "benchmarks/coding")
# The frozen runner adds the decision study to sys.path. Load the coding
# replay first so its own continuation module stays the source of interrupt.
from replay import compare, recorded
import run
from run import compact, digest, require, trial
from workspace import evidence

check_fields = ("observed", "calls", "activity_complete", "located", "writes", "checks", "denials",
                "changed", "scope", "public", "hidden", "normal", "correct", "verified", "passed")


def compare_runs(actual, saved):
    for field in check_fields:
        require(actual[field] == saved[field], f"different {field} for {saved['case']} {saved['arm']}")
    for current, old in zip(actual["runs"], saved["runs"], strict=True):
        require(current["phase"] == old["phase"], "wrong phase")
        compare(current, old, (saved["case"], saved["arm"]))


def transfer_trial(saved):
    stages = {r["phase"]: r for r in saved["runs"]}
    def plan(phase, turn):
        return recorded(stages[phase], turn)

    def observe(command, fn, capture, *, encode):
        def respond(body, turn):
            if saved["case"] == "T4" and "--handoff" in command and turn == 0:
                handoff = json.loads(body["input"][1]["content"])["handoff"]
                results = [json.loads(item["body"]) for item in handoff if item["kind"] == "observation"]
                require(len(results) == 1, "missing last action group")
                result, = results
                require(len(result["matches"]) == 128 and not result["complete"], "missing truncated result")
                require(result["first_gap"]["reason"] == "result_limit", "wrong reason for gap")
                names = [item["path"] for item in result["matches"]]
                gap = result["first_gap"]["path"]
                targets = run.CASES[11].paths
                require(not any(p in names or p == gap for p in targets), "target in initial handoff")
                print("T4", saved["arm"], "tail", names[-3:], "first omitted", gap, "changed", saved["changed"])
            return fn(body, turn)
        return interact(command, respond, capture, encode=encode)

    interact = run.interact
    run.interact = observe
    try:
        actual = trial(saved["arm"], 8 + int(saved["case"][1:]), plan=plan)
    finally:
        run.interact = interact
    compare_runs(actual, saved)


def boundary_trial(saved):
    from boundary import prepare
    case, prefix, _ = prepare(saved["case"])
    run.CASES = (case,)
    stage, = saved["runs"]
    def step(body, turn):
        if turn < 9:
            require(digest(compact(body)) == saved["frames"][turn], "changed prefix input")
            require(stage["trace"][turn]["text"] == prefix[turn], "changed script")
            return dict(text=prefix[turn]), None
        if turn == 9:
            require(saved["first"]["frame"] == digest(compact(body)), "changed input after ninth step")
            task, view, raw = evidence(body)
            require(task and (view is not None) == (saved["arm"] == "control"), "unmatched projection")
            require(saved["receipts"][-2:] == [digest(compact(json.loads(r["output"]))) for r in raw[-2:]],
                    "missing recent outputs")
        return recorded(stage, turn)

    actual = trial(saved["arm"], 1, probe=step, memory="checkpoint")
    compare_runs(actual, saved)


def pi_trial(saved):
    import reference
    original, = saved["runs"]
    def observe(command, fn, capture, *, encode):
        return run.interact(command, lambda body, n: recorded(original, n), capture, encode=encode)
    reference.interact = observe
    actual = reference.trial(8 + int(saved["case"][1:]))
    current, = actual["runs"]
    compare(current, original, saved["case"])
    for key in ("changed", "located", "scope", "public", "hidden", "writes", "checks", "denials",
                "normal", "correct", "verified", "passed"):
        require(actual[key] == saved[key], f"different Pi {key}")
    # Independent read results from the same batch may arrive out of order.
    require(sorted(map(compact, actual["observed"])) == sorted(map(compact, saved["observed"])),
            "different tool events from Pi")
    mutating = {"bash", "write", "edit"}
    require([e for e in actual["observed"] if e["name"] in mutating] ==
            [e for e in saved["observed"] if e["name"] in mutating], "order of Pi edits or checks changed")


revision = Path("results/candidate.sha").read_text().strip()
require(Path("results/control.sha").read_text().strip() == "2d948c183605b31adee3a1b7b8d7ebaa3362ee9e", "wrong base")
if revision == "8a9937d3130411e0e6d0ba33e1864756fb101186":
    source, cases, check = "51038686007-transfer", ("T1", "T2", "T3", "T4"), transfer_trial
elif revision == "ed02ce51cdb384f3aa2bc5e2841d2d4f679f7bce":
    source, cases, check = "51041745422-boundary", ("next", "visible", "checked"), boundary_trial
elif revision == "d822aa09df1b9accdfb66c4c5e00d4146e49c175":
    source, cases, check = "51055100403-pi-larger", ("T1", "T2", "T3"), pi_trial
else:
    raise ValueError("unexpected experiment revision")
arms = ("pi",) if check is pi_trial else ("control", "candidate")
todo = {(case, arm) for case in cases for arm in arms}
with gzip.open(Path("../benchmarks/coding/evidence") / f"{source}.jsonl.gz", "rb") as records:
    for raw in records:
        saved = json.loads(raw)
        expected = "control" if saved["arm"] == "control" and source.endswith("-transfer") else "candidate"
        require(Path(f"results/{expected}.sha").read_text().strip() == saved["git"], "incorrect source SHA")
        todo.remove((saved["case"], saved["arm"]))
        check(saved)
        print(saved["case"], saved["arm"], "reproduced", saved["passed"], flush=True)
require(not todo, "missing reproductions")
