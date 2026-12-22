"""One extra native turn at an otherwise identical Checkpoint boundary."""
from dataclasses import replace
import json
import os
from pathlib import Path
import sys

import run
from run import (CASES, CHECK, CORE, compact, digest, generate, hosted_reader, propose,
                 require, trial)
from workspace import evidence

LENGTH = 4096
PHASES = ("next", "visible", "checked")
FIND = propose("find_paths", {"directory": ".", "pattern": "**/*.py"})
SEARCH = propose("search_text", {"directory": "src", "file_pattern": "*.py", "query": "Quota service"})
VERIFY = propose("run_process", CHECK)


def page(i, include):
    # ASCII byte-aligned source. Keep other code present after the target.
    first = "# Quota service\n" if not i else ""
    if include:
        first += "\n" + CASES[0].core + "\n"
    block = "".join(f"def page_{i}_entry_{j}(record):\n"
                    f"    return record.get('item_{j}', 'unknown')\n\n" for j in range(31))
    data = first + block + "# end of helpers\n"
    require(len(data) < LENGTH - 2, "page overflow")
    return data + "#" + "-" * (LENGTH - len(data) - 2) + "\n"


def read_at(i):
    return propose("read_file", {"path": CORE, "offset": i*LENGTH, "length": LENGTH})


def prepare(phase):
    count = 5 if phase == "checked" else 7
    target = count if phase == "next" else count - 1
    core = "".join(page(i, i == target) for i in range(8))
    require(len(core) == LENGTH * 8 and core.index(CASES[0].fixes[0][1]) // LENGTH == target,
            "misplaced repair")
    case = replace(CASES[0], core=core)
    path, old, new = case.fixes[0]
    edit = propose("edit_file", dict(path=path, old_text=old, new_text=new))
    prefix = [FIND, SEARCH] + [read_at(i) for i in range(count)]
    tail = []
    if phase == "checked":
        prefix.extend([edit, VERIFY])
    else:
        if phase == "next":
            tail.append(read_at(count))
        tail.extend([edit, VERIFY])
    require(len(prefix) == 9, "missing first checkpoint")
    tail.append("Verified the fix.")
    return case, prefix, tail


def sequence(arm, phase, reader):
    case, prefix, tail = prepare(phase)
    run.CASES = (case,)
    trigger = 8 if arm == "control" else 9
    frames = []
    receipts = []
    first = {}
    if reader:
        reader[0].reset()

    def step(body, turn):
        task, view, raw = evidence(body)
        if turn <= 9:
            require(task and (view is not None) == (turn == 9 and trigger == 8), "unexpected projection")
            if turn:
                latest = raw[-1]
                require(latest["status"] == "ok", "failed scripted action")
                result = json.loads(latest["output"])
                receipts.append(digest(compact(result)))
                if 3 <= turn <= (7 if phase == "checked" else 9):
                    require(result["path"] == CORE and result["bytes"] == LENGTH and
                            result["next_offset"] == (turn - 2) * LENGTH, "not a continuing range")
                if phase == "checked" and turn >= 8:
                    require(result.get("applied") if turn == 8 else result["exit_code"] == 0,
                            "invalid checked prefix")
        if turn < 9:
            frames.append(digest(compact(body)))
            return {"text": prefix[turn]}, None
        if turn == 9:
            require(len(raw) == (2 if trigger == 8 else 9), "unexpected retained results")
            first.update(raw=len(raw), projected=view is not None, frame=digest(compact(body)),
                         visible=[digest(compact(json.loads(t["output"]))) for t in raw[-2:]])
        if reader is None:
            return {"text": tail[turn-9]}, None
        return generate(reader, body, turn)

    record = trial(arm, 1, memory="checkpoint", probe=step)
    stage, = record["runs"]
    require(first and len(frames) == len(receipts) == 9 and first["visible"] == receipts[-2:],
            "different recent receipts")
    require(10 <= len(stage["trace"]) <= 14, "probe stopped before decision")
    if reader is None:
        require(record["passed"] and record["located"], "broken offline repair")
    record.update(case=phase, trigger=trigger, frames=frames, receipts=receipts, first=first,
                  git=Path("results/candidate.sha").read_text().strip())
    return record


def pair(phase, reader=None):
    runs = []
    for arm in ("control", "candidate")[::-1 if phase == "visible" else 1]:
        r = sequence(arm, phase, reader)
        if reader:
            r.update(model=reader[1])
            Path(f"results/{phase}-{arm}.json").write_text(compact(r) + "\n")
        print(phase, arm, r["passed"], r["verified"], r["first"]["raw"], flush=True)
        runs.append(r)
    a,b = runs
    require(a["frames"] == b["frames"] and a["receipts"] == b["receipts"] and
            a["first"]["visible"] == b["first"]["visible"] and a["first"]["frame"] != b["first"]["frame"],
            "mismatched first nine requests or evidence")


if __name__ == "__main__":
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
            "hosted only")
    if len(sys.argv) == 1:
        for phase in PHASES:
            pair(phase)
    else:
        phase, = sys.argv[1:]
        require(phase in PHASES, "unknown case")
        pair(phase, hosted_reader("14B"))
