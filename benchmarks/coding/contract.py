"""Offline release check against the already measured candidate paths."""
from pathlib import Path
import json
import os

from continuation import interrupt
from replay import compare, recorded
from report import FROZEN, audit, stored_trials
from run import compact, digest, require, trial


def verify(saved, handoff_policy):
    key = (saved["model"], saved.get("case", saved.get("situation")), saved.get("memory"))
    decisions = {}
    for arm in ("control", "candidate"):
        def respond(phase, turn, body):
            packet = json.loads(compact(body))
            header = packet["input"].pop(0)
            require(header["role"] == "developer", f"missing policy {key}")
            signature = (digest(compact(header)), digest(compact(packet)))
            point = phase, turn
            if arm == "control":
                require(point not in decisions, f"repeated request {key}")
                decisions[point] = signature
            else:
                policy, payload = decisions[point]
                if phase == "resume":
                    require(policy != handoff_policy, f"expected a different historical policy {key}")
                    policy = handoff_policy
                require(signature == (policy, payload), f"changed request {key} {point}")
            return recorded(stages[phase], turn)

        if "runs" in saved:
            stages = {stage["phase"]: stage for stage in saved["runs"]}
            result = trial(arm, saved["case"], plan=respond, memory=saved["memory"])
            require(len(result["runs"]) == len(stages), f"different stages {key}")
            for run in result.pop("runs"):
                compare(run, stages[run["phase"]], key)
            result.pop("arm")
        else:
            stages = {"resume": saved["run"]}
            result = interrupt(arm, saved["situation"], replay=lambda n, body: respond("resume", n, body))
            compare(result.pop("run"), saved["run"], key)
            result.pop("arm")
            expected = handoff_policy if arm == "candidate" else saved["policy"]
            require(result.pop("policy") == expected, f"handoff policy mismatch {key}")
        for field, value in result.items():
            require(value == saved[field], f"changed {field} for {key}")
    return len(decisions), sum(phase == "resume" for phase, _ in decisions)


if __name__ == "__main__":
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
            "hosted only")
    require(Path("results/control.sha").read_text().strip() == FROZEN, "wrong measured peer")
    records = list(map(json.loads, stored_trials("handoff-frozen")))
    policies = {r["policy"] for r in records if r["arm"] == "control"}
    original, = policies
    require(original == "fef643544a8a2fd297ff6a26528f1b47b3c38536c485f8302ad75a411a91765a",
            "unexpected main instructions")
    outcomes = []
    for mode in ("decision", "checkpoint", "handoff-frozen"):
        if mode != "handoff-frozen":
            audit([], mode)
        group = [verify(item, original) for item in map(json.loads, stored_trials(mode)) if item["arm"] == "candidate"]
        print(mode, "candidate trajectories", len(group), "requests", sum(n for n, _ in group),
              "resumed requests", sum(n for _, n in group), flush=True)
        outcomes.extend(group)
    require(len(outcomes) == 41, "missing candidate records")
    print("All 41 candidate paths retained the original observations, actions and grades.")
