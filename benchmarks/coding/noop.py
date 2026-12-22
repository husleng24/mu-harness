"""Test what happens immediately after a confirmed unchanged edit."""
import json
import os
from pathlib import Path
import sys

from run import (CASES, CORE, CHECK, compact, digest, generate, generated_calls, hosted_reader,
                 propose, read, require, trial)
from workspace import evidence

PREFIX = json.loads(Path(__file__).with_name("prefix.json").read_text())
HINT = "No change. old_text and new_text are identical."


def clean_request(body, arm):
    output = evidence(body)[2][-1]
    require(output["status"] == "ok", "not a successful edit")
    edit = json.loads(output["output"])
    require(edit["applied"] is False and edit["error"] == "none", "not a no-op")
    if arm == "control":
        require("hint" not in edit, "unexpected baseline hint")
        return digest(compact(body))
    require(edit["hint"] == HINT, "missing hint")
    # Remove only the exact optional field (possibly inside nested JSON).
    original = compact(body)
    addition = ',"hint":' + compact(HINT)
    for _ in range(6):
        if original.count(addition) == 1:
            return digest(original.replace(addition, ""))
        addition = json.dumps(addition)[1:-1]
    raise ValueError("cannot isolate hint")


def execute(arm, i, reader):
    case = CASES[i - 1]
    original = PREFIX[str(i)]
    prefix = original["text"]
    require(not reader or reader[1] == original["model"], "wrong model")
    prompts = []
    if reader is None:
        answers = [read(path) for path, _, _ in case.fixes if path != CORE]
        answers += [propose("edit_file", dict(path=path, old_text=old, new_text=new))
                    for path, old, new in case.fixes] + [propose("run_process", CHECK), "Fixed and checked."]

    def step(body, turn):
        if turn < len(prefix):
            prompts.append(digest(compact(body)))
            return {"text": prefix[turn]}, None
        if turn == len(prefix):
            prompts.append(clean_request(body, arm))
        if reader is None:
            return {"text": answers[turn-len(prefix)]}, None
        return generate(reader, body, turn)

    row = trial(arm, i, reader, plan=step, memory=original["memory"])
    run, = row["runs"]
    n = len(prefix)
    require(len(prompts) == n + 1 and len(run["trace"]) > n, "unreached check")
    if reader and arm == "control":
        require(run["trace"][n]["prompt"] == original["prompt"], "original prompt did not reproduce")
    later = [c for c in generated_calls(run)[n:] if c["name"] == "edit_file"]
    repeats = sum("new_text" in c["arguments"] and c["arguments"].get("old_text") == c["arguments"]["new_text"]
                  for c in later)
    row.update(memory=original["memory"], original=original["sha256"], git=Path(f"results/{arm}.sha").read_text().strip(),
               common=prompts, fixed=n, identical=repeats)
    return row


if __name__ == "__main__":
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
            "hosted only")
    size = sys.argv[1]
    reader = hosted_reader(size) if size != "controls" else None
    for i in map(int, sys.argv[2:]):
        require(i in (6, 7), "unknown task")
        prompts = set()
        for arm in ("control", "candidate")[::1 if i == 6 else -1]:
            row = execute(arm, i, reader)
            prompts.add(tuple(row["common"]))
            if reader:
                row.update(model=reader[1])
                Path(f"results/{size}-{i}-{arm}.json").write_text(compact(row) + "\n")
            else:
                require(row["passed"] and row["writes"] == len(CASES[i - 1].fixes), "unexpected control grade")
            print(size, i, arm, row["identical"], row["correct"], row["passed"], flush=True)
        require(len(prompts) == 1, "another input changed")
