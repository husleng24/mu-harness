"""Re-execute published tool sequences on the hosted fixture, without inference."""
import itertools
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from continuation import interrupt
from extended import program
from report import ARMS, BASE, CONFIRMATION, FROZEN, MODELS, QWEN14, audit, stored_trials
from run import CASES, put, require, trial, verify


def recorded(stage, turn):
    # A generation stop precedes parsing. An invalid response must reach
    # and fail the very same parser again.
    stop = stage["error"] if turn + 1 == len(stage["trace"]) else None
    require(stop in (None, "invalid_response", "context_limit", "generation_limit"), f"unknown stop {stop}")
    return {"text": stage["trace"][turn]["text"]}, None if stop == "invalid_response" else stop


def compare(actual, original, identity):
    for key in ("exit", "answer", "error"):
        require(actual[key] == original[key], f"changed {key} for {identity}")
    require(len(actual["trace"]) == len(original["trace"]), f"changed request count for {identity}")


def replay(saved):
    identity = (saved["model"], saved["case"], saved["memory"], saved["arm"])
    stages = {r["phase"]: r for r in saved["runs"]}

    def plan(phase, turn):
        return recorded(stages[phase], turn)

    extra = program(saved["case"]) if saved["correct"] else None
    actual = trial(saved["arm"], saved["case"], plan=plan, memory=saved["memory"], extra_check=extra)
    for key in ("observed", "calls", "activity_complete", "located", "writes", "checks", "denials",
                "changed", "scope", "public", "hidden", "normal", "correct", "verified", "passed"):
        require(actual[key] == saved[key], f"changed {key} for {identity}")
    require(len(actual["runs"]) == len(stages), f"changed phases for {identity}")
    for run in actual["runs"]:
        compare(run, stages[run["phase"]], identity)
    # New inputs cannot change historical grades. Report exceptions separately.
    if saved["correct"]:
        print("Additional checks", *identity, actual["extra"], flush=True)
        return actual["extra"]
    return None


def extra_controls():
    for index, case in enumerate(CASES, 1):
        for fixed in (False, True):
            with TemporaryDirectory() as root:
                work = put(root, case.files(fixed))
                require(verify(work, program(index)) == fixed, f"invalid additional checker for {index}")
    print("Additional checks rejected all eight defects and accepted all eight fixes", flush=True)


def handoffs(candidate):
    scenarios = ("unchanged", "reverted", "reverted_after_check")
    models = MODELS if candidate == FROZEN else (QWEN14,)
    todo = set(itertools.product(models, scenarios, ARMS))
    count = len(todo)
    group = "handoff-frozen" if candidate == FROZEN else "handoff-confirmation"
    for line in stored_trials(group):
        saved = json.loads(line)
        arm = saved["arm"]
        identity = (saved["model"], saved["situation"], arm)
        require(identity in todo and saved["git"] == (BASE if arm == "control" else candidate),
                f"unexpected handoff {identity}")
        todo.remove(identity)
        # Rebuild the prefix and the interrupted workspace in fresh processes.
        # The archived evidence and original goal must match before grading.
        actual = interrupt(arm, saved["situation"], replay=lambda n: recorded(saved["run"], n))
        compare(actual.pop("run"), saved["run"], identity)
        for key, value in actual.items():
            require(saved[key] == value, f"changed {key} for {identity}")
    require(not todo, f"missing handoffs {todo}")
    print(f"{count} interrupted workspaces, handoffs and grades reproduced", flush=True)


if __name__ == "__main__":
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
            "hosted only")
    candidate = Path("results/candidate.sha").read_text().strip()
    require(Path("results/control.sha").read_text().strip() == BASE and candidate in (FROZEN, CONFIRMATION),
            "wrong source checkout")
    profiles = ("decision", "checkpoint") if candidate == FROZEN else ("confirmation",)
    extra_controls()
    for profile in profiles:
        rows = audit([], profile)
        checks = [replay(json.loads(line)) for line in stored_trials(profile)]
        print(f"{profile}: additional checks passed {checks.count(True)}/{len(checks) - checks.count(None)}")
        print(f"{profile}: {len(rows)} action sequences, exit states and grades reproduced", flush=True)
    handoffs(candidate)
