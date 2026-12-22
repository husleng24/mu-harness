"""Replay the final paired candidate through both CLI display modes, without inference."""
import hashlib
import json
import os
from tempfile import TemporaryDirectory

from replay import compare, recorded
from report import audit, stored_trials
from run import CASES, command, exchange, grade_files, interact, put, require


def check(saved, detailed):
    index = saved["case"]
    case = CASES[index - 1]
    requests = []
    with TemporaryDirectory() as root:
        work = put(root, case.files())
        for stage in saved["runs"]:
            cmd = command(work, "candidate", case, stage["phase"])
            if not detailed:
                cmd.remove("--activity")
            actual = interact(cmd, lambda body, turn: recorded(stage, turn), True, encode=exchange)
            identity = index, stage["phase"], detailed
            compare(actual, stage, identity)
            requests.extend(t["request"] for t in actual["trace"])
            log = actual["diagnostic"]
            require(("activity turn=" in log) == detailed and "Activity report incomplete" not in log,
                    f"wrong report mode for {identity}")
            if not detailed:
                require("path=" not in log, f"unexpected path disclosure for {identity}")
            require("Verification " not in stage["diagnostic"], f"unexpected historical warning for {identity}")
            # 2 ended after a failed check. 3 claimed success with no check.
            # 4 was stopped by the journal and must keep its original error.
            expected = {2: "nonzero", 3: "no recorded normal"}.get(index)
            lines = [line for line in log.splitlines() if line.startswith("Verification ")]
            require((len(lines) == 1 and expected in lines[0]) if expected else not lines,
                    f"wrong verification notice for {identity}")
        grade = grade_files(work, case)
        require(all(saved[k] == v for k, v in grade.items()), f"changed grade for {index}")
        files = {name: hashlib.sha256((work / name).read_bytes()).digest() for name in case.files()}
        return requests, files


if __name__ == "__main__":
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
            "hosted only")
    audit([], "confirmation")
    todo = set(range(1, 9))
    for raw in stored_trials("confirmation"):
        saved = json.loads(raw)
        if saved["arm"] == "candidate":
            todo.remove(saved["case"])
            requests, files = check(saved, False)
            require((requests, files) == check(saved, True), "changing report mode changed requests or files")
            print("Reproduced", saved["case"], "with and without --activity, requests", len(requests), flush=True)
    require(not todo, "missing confirmation cases")
