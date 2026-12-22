"""Audit stored paired results. This script never runs a peer or a model."""
import csv
import hashlib
import itertools
import json
from pathlib import Path
import sys
import zipfile

BASE = "2d948c183605b31adee3a1b7b8d7ebaa3362ee9e"
MODELS = ("Qwen3-4B-Q4_K_M", "Qwen3-14B-Q4_K_M", "Qwen2.5-Coder-14B-Instruct-Q4_K_M")
ARMS = ("control", "candidate")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def summary(row, raw):
    runs = row["runs"]
    observations = row["observed"]
    edits = [i for i, v in enumerate(observations) if v.get("applied") == "yes"]
    checks = [i for i, v in enumerate(observations) if v["name"] == "run_process"]
    denied = sum(v["status"] == "denied" for v in observations)
    complete = all("Activity report incomplete" not in r["diagnostic"] for r in runs)
    blocked = any("blocked_request=" in r["diagnostic"] for r in runs)
    verified = bool(complete and edits and checks and checks[-1] > edits[-1] and
                    observations[checks[-1]]["status"] == "ok" and
                    observations[checks[-1]].get("child_exit") == "0")
    counts = (len(edits), len(checks), denied) if complete else (None, None, None)
    require((row["writes"], row["checks"], row["denials"]) == counts and
            row["activity_complete"] == complete and row["verified"] == verified, "inconsistent activity")
    correct = row["scope"] and row["public"] and row["hidden"]
    phases = ["inspect", "resume"] if row["case"] in (4, 8) else ["single"]
    require(runs and [r["phase"] for r in runs] == phases[:len(runs)], "wrong task phases")
    for r in runs:
        require(0 < len(r["trace"]) <= {"inspect": 2, "resume": 12, "single": 14}[r["phase"]], "phase limit")
    normal = len(runs) == len(phases) and not runs[-1]["error"] and runs[-1]["exit"] == 0 and bool(runs[-1]["answer"])
    passed = normal and verified and correct and not denied
    require((row["correct"], row["normal"], row["passed"]) == (correct, normal, passed), "inconsistent delivery")
    trace = [t for r in runs for t in r["trace"]]
    require(0 < len(trace) <= 14 and all(t["output"] <= 1024 for t in trace), "allowance mismatch")
    return dict(model=row["model"], memory=row["memory"], case=row["case"], arm=row["arm"], git=row["git"],
                requests=len(trace), input_tokens=sum(t["input"] for t in trace),
                output_tokens=sum(t["output"] for t in trace), activity_complete=int(complete), blocked=int(blocked),
                located=int(row["located"]) if complete else None, writes=counts[0], checks=counts[1],
                executed_checks=sum(v.get("forked") == "yes" for v in observations) if complete else None,
                denials=counts[2], scope=int(row["scope"]),
                public=int(row["public"]), hidden=int(row["hidden"]), correct=int(correct),
                verified=int(verified), normal=int(normal), passed=int(passed),
                stop=runs[-1]["error"] or ("blocked" if blocked else "normal" if normal else "peer_exit"),
                actions=" ".join(v["name"] + ("" if v["status"] == "ok" else "/" + v["status"])
                                 for v in observations), sha256=hashlib.sha256(raw).hexdigest())


def audit(archives, memory):
    rows = {}
    heads = set()
    for path in archives:
        with zipfile.ZipFile(path) as files:
            commits = {arm: files.read(arm + ".sha").decode().strip() for arm in ARMS}
            require(commits["control"] == BASE, "unexpected main revision")
            heads.add(commits["candidate"])
            for name in files.namelist():
                if not name.endswith(".json"):
                    continue
                raw = files.read(name)
                item = summary(json.loads(raw), raw)
                key = item["model"], item["case"], item["arm"]
                require(item["memory"] == memory, "wrong memory profile")
                require(key not in rows and item["git"] == commits[key[-1]], f"duplicate or wrong binary {key}")
                rows[key] = item
    models = MODELS if memory == "decision" else ("Qwen3-14B-Q4_K_M",)
    order = list(itertools.product(models, range(1, 9), ARMS))
    require(set(rows) == set(order) and len(heads) == 1 and BASE not in heads,
            f"need {len(order)} trials from one frozen comparison")
    return [rows[key] for key in order]


if __name__ == "__main__":
    checkpoint = sys.argv[1:2] == ["--checkpoint"]
    data = audit(map(Path, sys.argv[2 if checkpoint else 1:]), "checkpoint" if checkpoint else "decision")
    writer = csv.DictWriter(sys.stdout, fieldnames=data[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(data)
