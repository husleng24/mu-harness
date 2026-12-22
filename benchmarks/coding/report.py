"""Audit stored paired results. This script never runs a peer or a model."""
import argparse
import csv
import gzip
import hashlib
import itertools
import json
from pathlib import Path
import re
import sys
import zipfile

BASE = "2d948c183605b31adee3a1b7b8d7ebaa3362ee9e"
FROZEN = "c37c4935c19dc15d1822b114ba525baf20e70097"
CONFIRMATION = "3240586e642a194c362ef18560d61e2178f52eba"
EVIDENCE = Path(__file__).with_name("evidence")
QWEN14 = "Qwen3-14B-Q4_K_M"
MODELS = ("Qwen3-4B-Q4_K_M", QWEN14, "Qwen2.5-Coder-14B-Instruct-Q4_K_M")
ARMS = ("control", "candidate")
REQUEST_LIMIT = {"inspect": 2, "resume": 12, "single": 14}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def after_failure(events, complete):
    # Additional diagnostics, never part of the acceptance predicate. A
    # command denial, timeout or launch error is not a failing project test.
    failed = [i for i, e in enumerate(events) if e["name"] == "run_process" and e["status"] == "error" and
              e.get("forked") == "yes" and e.get("child_exit", "").isdigit() and int(e["child_exit"]) > 0 and
              e["launch_errno"] == e["signal"] == "0" and e["timed_out"] == e["cancelled"] == "no"]
    if not complete or not failed:
        return (0 if complete else None), None, None
    # Only the single or resume phase has process access. A proposal from
    # the same batch was chosen before the outcome could reach the model.
    first = failed[0]
    later = [e for e in events[first+1:] if e["model"] != events[first]["model"]]
    return len(failed), int(bool(later)), int(any(e.get("applied") == "yes" for e in later))


def outcome(row):
    # Mutually exclusive observable gaps, not a judgment of why the model
    # failed. Localization is optional and never overrides a valid repair.
    if not row["activity_complete"]:
        return "unknown_activity"
    if not row["calls"]:
        return "no_tool_call"
    if not row["writes"]:
        return "no_change"
    if not row["correct"]:
        return "incorrect"
    if not row["verified"]:
        return "unverified"
    if row["denials"]:
        return "denied"
    return "delivered" if row["normal"] else "unfinished"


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
    phases = ["inspect", "resume"] if row["case"] in (4, 8, "T4") else ["single"]
    require(runs and [r["phase"] for r in runs] == phases[:len(runs)], "wrong task phases")
    logged = []
    for r in runs:
        require(0 < len(r["trace"]) <= REQUEST_LIMIT[r["phase"]], "phase limit")
        log = r["diagnostic"]
        require("memory=" + row["memory"] + " " in log, "wrong CLI memory selection")
        for line in log.splitlines():
            if line.startswith("activity turn=") and " observed " in line:
                logged.append(dict(re.findall(r"(\w+)=(\S+)", line)))
    require(len(logged) == len(observations), "missing activity")
    for event, detail in zip(observations, logged):
        # The path in a mutation diagnostic can be unknown or quoted.
        require(all(event.get(k) == detail.get(k) for k in
                    ("turn", "request", "model", "action", "status", "applied", "forked", "child_exit")),
                "inconsistent observation")
    normal = len(runs) == len(phases) and not runs[-1]["error"] and runs[-1]["exit"] == 0 and bool(runs[-1]["answer"])
    passed = normal and verified and correct and not denied
    require((row["correct"], row["normal"], row["passed"]) == (correct, normal, passed), "inconsistent delivery")
    gap = outcome(row)
    require((gap == "delivered") == passed, "inconsistent outcome")
    trace = [t for r in runs for t in r["trace"]]
    require(0 < len(trace) <= 14 and all(t["output"] <= 1024 for t in trace), "allowance mismatch")
    failures, continued, wrote = after_failure(observations, complete)
    last = runs[-1]
    stop = last["error"] or ("blocked" if blocked else "normal" if normal else "peer_exit")
    # The inspect phase is deliberately interrupted. Only a recorded limit
    # on the last phase explains why a run failed to return its final answer.
    if stop == "peer_exit" and "memory_error=budget" in last["diagnostic"].split():
        require(len(last["trace"]) == REQUEST_LIMIT[last["phase"]], "unexpected dispatch budget")
        stop = "request_limit"
    return dict(model=row["model"], memory=row["memory"], case=row["case"], arm=row["arm"], git=row["git"],
                requests=len(trace), input_tokens=sum(t["input"] for t in trace),
                output_tokens=sum(t["output"] for t in trace), activity_complete=int(complete), blocked=int(blocked),
                located=int(row["located"]) if complete else None, writes=counts[0], checks=counts[1],
                executed_checks=sum(v.get("forked") == "yes" for v in observations) if complete else None,
                failed_checks=failures, acted_after_failure=continued, wrote_after_failure=wrote,
                denials=counts[2], scope=int(row["scope"]),
                public=int(row["public"]), hidden=int(row["hidden"]), correct=int(correct),
                verified=int(verified), normal=int(normal), passed=int(passed), outcome=gap,
                stop=stop,
                actions=" ".join(v["name"] + ("" if v["status"] == "ok" else "/" + v["status"])
                                 for v in observations), sha256=hashlib.sha256(raw).hexdigest())


def stored_trials(group):
    run = 51037193869 if group in ("confirmation", "handoff-confirmation") else 51004347830
    with gzip.open(EVIDENCE / f"{run}-{group}.jsonl.gz", "rb") as records:
        yield from records


def trial_bytes(archives, group):
    if not archives:
        candidate = CONFIRMATION if group == "confirmation" else FROZEN
        for raw in stored_trials(group):
            yield {"control": BASE, "candidate": candidate}, raw
    for path in archives:
        with zipfile.ZipFile(path) as files:
            commits = {arm: files.read(arm + ".sha").decode().strip() for arm in ARMS}
            require(commits["control"] == BASE, "unexpected main revision")
            for name in files.namelist():
                if name.endswith(".json"):
                    yield commits, files.read(name)


def audit(archives, group):
    memory = "decision" if group == "confirmation" else group
    rows = {}
    heads = set()
    for commits, raw in trial_bytes(archives, group):
        heads.add(commits["candidate"])
        item = summary(json.loads(raw), raw)
        key = item["model"], item["case"], item["arm"]
        require(item["memory"] == memory, "wrong memory profile")
        require(key not in rows and item["git"] == commits[key[-1]], f"duplicate or wrong binary {key}")
        rows[key] = item
    if group == "confirmation":
        require(heads == {CONFIRMATION}, "different follow-up revision or seed")
    models = MODELS if group == "decision" else (QWEN14,)
    order = list(itertools.product(models, range(1, 9), ARMS))
    require(set(rows) == set(order) and len(heads) == 1 and BASE not in heads,
            f"need {len(order)} trials from one frozen comparison")
    return [rows[key] for key in order]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    groups = parser.add_mutually_exclusive_group()
    groups.add_argument("--checkpoint", dest="group", action="store_const", const="checkpoint")
    groups.add_argument("--confirmation", dest="group", action="store_const", const="confirmation",
                        help="Audit the second seed on the final default configuration")
    parser.add_argument("archives", nargs="*", type=Path, help="Paired Actions ZIP files, default to stored evidence")
    args = parser.parse_args()
    data = audit(args.archives, args.group or "decision")
    writer = csv.DictWriter(sys.stdout, fieldnames=data[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(data)
