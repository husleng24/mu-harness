"""Re-execute published tool sequences on the hosted fixture, without inference."""
import itertools
import json
import os
from pathlib import Path

from continuation import interrupt
from report import ARMS, BASE, FROZEN, MODELS, audit, stored_trials
from run import require, trial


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

    actual = trial(saved["arm"], saved["case"], plan=plan, memory=saved["memory"])
    for key in ("observed", "calls", "activity_complete", "located", "writes", "checks", "denials",
                "changed", "scope", "public", "hidden", "normal", "correct", "verified", "passed"):
        require(actual[key] == saved[key], f"changed {key} for {identity}")
    require(len(actual["runs"]) == len(stages), f"changed phases for {identity}")
    for run in actual["runs"]:
        compare(run, stages[run["phase"]], identity)


def handoffs():
    scenarios = ("unchanged", "reverted", "reverted_after_check")
    todo = set(itertools.product(MODELS, scenarios, ARMS))
    for line in stored_trials("handoff-frozen"):
        saved = json.loads(line)
        arm = saved["arm"]
        identity = (saved["model"], saved["situation"], arm)
        require(identity in todo and saved["git"] == (BASE if arm == "control" else FROZEN),
                f"unexpected handoff {identity}")
        todo.remove(identity)
        # Rebuild the prefix and the interrupted workspace in fresh processes.
        # The archived evidence and original goal must match before grading.
        actual = interrupt(arm, saved["situation"], replay=lambda n: recorded(saved["run"], n))
        compare(actual.pop("run"), saved["run"], identity)
        for key, value in actual.items():
            require(saved[key] == value, f"changed {key} for {identity}")
    require(not todo, f"missing handoffs {todo}")
    print("18 interrupted workspaces, handoffs and grades reproduced", flush=True)


if __name__ == "__main__":
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
            "hosted only")
    for arm, revision in (("control", BASE), ("candidate", FROZEN)):
        require(Path(f"results/{arm}.sha").read_text().strip() == revision, "wrong source checkout")
    for profile in ("decision", "checkpoint"):
        rows = audit([], profile)
        for line in stored_trials(profile):
            replay(json.loads(line))
        print(f"{profile}: {len(rows)} action sequences, exit states and grades reproduced", flush=True)
    handoffs()
