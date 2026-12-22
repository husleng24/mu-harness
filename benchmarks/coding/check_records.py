"""Match every published score to its exact public record. Runs no trial code."""
import csv
import gzip
import hashlib
import json

from report import EVIDENCE, require, summary


def check_handoff(row, trial):
    run = trial["run"]
    complete = "Activity report incomplete" not in run["diagnostic"]
    normal = not run["error"] and run["exit"] == 0 and bool(run["answer"])
    require(trial["dispatches"] == 70 and trial["archived"] == 201, "wrong interrupted prefix")
    require(int(row["requests"]) == len(run["trace"]) <= 12 and
            row["first_prompt"] == run["trace"][0]["prompt"], "wrong handoff requests")
    require(int(row["complete"]) == complete == trial.get("activity_complete", True) and
            int(row["normal"]) == normal == trial["normal"] and
            int(row["blocked"]) == ("blocked_request=" in run["diagnostic"]), "wrong handoff stop")
    if not complete:
        require(not row["applied"] and not row["justified"] and not trial["passed"], "missing activity credited")
        return
    events = trial["observed"]
    writes = [i for i, e in enumerate(events) if e.get("applied") == "yes"]
    require(int(row["applied"]) == trial["fresh_writes"] == len(writes) and
            int(row["justified"]) == trial["justified"], "wrong handoff edits")
    if "situation" in row:
        reads = [i for i, e in enumerate(events) if e["name"] == "read_file" and e["status"] == "ok" and
                 e["path"] == trial["source"] and e["offset"] <= trial["start"] and
                 e["offset"] + e["length"] >= trial["start"] + trial["length"]]
        edits = [e for e in events if e["name"] in ("edit_file", "write_file")]
        # A read and edit proposed in the same batch do not establish that
        # the model saw the read result before deciding to change the file.
        justified = (trial["proposed_edits"] == 0 if trial["situation"] == "unchanged" else
                     bool(writes and reads and edits and int(events[reads[0]]["model"]) < int(edits[0]["model"])))
        require(int(row["covered"]) == trial["covered"] == bool(reads) and
                int(row["proposed_edits"]) == trial["proposed_edits"] and justified == trial["justified"],
                "unjustified continuation")


def check_pi(row, trial):
    run, = trial["runs"]
    events = trial["observed"]
    logged = [json.loads(line[6:]) for line in run["diagnostic"].splitlines() if line.startswith("audit ")]
    require(logged == events and "gate ready" in run["diagnostic"], "missing Pi audit")
    require(int(row["requests"]) == len(run["trace"]) <= 14, "wrong Pi request count")
    writes = [i for i, e in enumerate(events) if e.get("applied") is True]
    checks = [i for i, e in enumerate(events) if e["name"] == "bash"]
    verified = bool(writes and checks and checks[-1] > writes[-1] and events[checks[-1]]["status"] == "ok")
    normal = run["exit"] == 0 and not run["error"] and bool(run["answer"])
    require(int(row["writes"]) == len(writes) and int(row["checks"]) == len(checks) and
            int(row["denials"]) == sum(e["status"] == "denied" for e in events), "wrong Pi activity")
    require(trial["verified"] == verified and int(row["normal"]) == normal == trial["normal"] and
            row["changed"] == " ".join(trial["changed"]), "inconsistent Pi result")


def check_delivery(row, trial):
    correct = all(trial[k] for k in ("public", "hidden", "scope"))
    denied = any(e["status"] == "denied" for e in trial["observed"])
    passed = (trial.get("activity_complete", True) and correct and trial["normal"] and trial["verified"]
              and trial.get("justified", True) and not denied)
    require(row["model"] == trial["model"] and row["case"] == str(trial.get("case", trial.get("situation"))),
            "wrong model or case")
    if "arm" in row:
        require(row["arm"] == trial["arm"] and row["git"] == trial["git"], "wrong peer")
    if "situation" in row:
        require(row["situation"] == trial["situation"], "wrong interrupted state")
    if "situation" in trial:
        check_handoff(row, trial)
    if trial.get("client") == "Pi 1.10.0":
        check_pi(row, trial)
    if "format" in row:
        require(row["format"] == {"checkpoint": "string", "object": "object"}[trial["arm"]], "wrong presentation")
    if "trigger" in row:
        first = trial["first"]
        trigger, retained = {"control": (8, 2), "candidate": (9, 9)}[row["arm"]]
        require(int(row["trigger"]) == trial["trigger"] == trigger and
                int(row["retained"]) == first["raw"] == retained and first["projected"] == (trigger == 8),
                "wrong checkpoint boundary")
        require(len(trial["frames"]) == len(trial["receipts"]) == int(row["scripted"]) == 9 and
                first["visible"] == trial["receipts"][-2:] and
                int(row["model_requests"]) == len(trial["runs"][0]["trace"]) - 9, "wrong prefix")
        events = trial["observed"]
        require(len(events) >= 9 and all(e["status"] == "ok" for e in events[:9]), "failed script")
        tail = events[9:]
        require(int(row["fresh_writes"]) == sum(e.get("applied") == "yes" for e in tail) and
                int(row["successful_checks"]) == sum(e["name"] == "run_process" and e["status"] == "ok" and
                                                       e.get("child_exit") == "0" for e in tail),
                "wrong post-boundary actions")
        require(int(row["read_next"]) == any(e["name"] == "read_file" and e["status"] == "ok" and
                                              e["path"] == "src/core.py" and e["offset"] == 28672 for e in tail),
                "wrong post-boundary read")
    require(passed == trial["passed"], "inconsistent grade")
    for key, value in (("correct", correct), ("verified", trial["verified"]), ("passed", passed)):
        require(row[key] == str(int(value)), f"inconsistent {key}")


def check_project(row, trial):
    require(row["valid"] == str(int(trial["valid"])) and row["error"] == (trial["error"] or ""),
            "inconsistent trial status")
    require(row["checksum"] == trial["checksum"] and row["model"] == trial["model"]["model"] and
            trial["task"].startswith("datacurve/" + row["project"] + "-"), "wrong task")
    model = trial["model"]
    require(row["delivery"] == model["delivery"] and row["stop"] == model["stop"], "wrong project stop")
    turns = model["turns"]
    calls = [(tool, status) for turn in turns
             for tool, status in zip(turn.get("calls", []), turn.get("statuses", []))]
    require(int(row["requests"]) == len(turns) and int(row["reads_ok"]) == calls.count(("read_file", "ok")),
            "wrong request or read count")
    require(int(row["repeated"]) == sum(turn.get("repeated", 0) for turn in turns), "wrong repeated count")
    require(row["observations"] == " ".join(tool if status == "ok" else f"{tool}/{status}"
                                             for tool, status in calls), "wrong tool observations")
    if row["run"] == "51004577552":
        # A single completed group per step puts the first new input at
        # request 10. Eight trigger groups and two retained give stride 7.
        require(all(len(t["calls"]) == len(t["statuses"]) == 1 for t in turns[:-1]), "unexpected history")
        projected = turns[9::7]
        require(int(row["checkpoint_turns"]) == len(projected) and
                int(row["checkpoint_find"]) == sum(t.get("calls") == ["find_paths"] for t in projected),
                "wrong number of lookups after a checkpoint")
    if not trial["valid"]:
        # The verifier can still score the abandoned workspace. Its output is
        # preserved in the archive, but never credited as a valid model trial.
        require(trial["error"] == "AgentTimeoutError" and model["stop"] == "interrupted" and
                all(row[k] == "" for k in ("f2p", "p2p", "reward")), "invalid scored trial")
        return
    score = trial["rewards"]
    solved = score["f2p_passed"] == score["f2p_total"] and score["p2p_passed"] == score["p2p_total"]
    require(score["reward"] == int(solved), "inconsistent repository reward")
    for col, key in (("f2p", "f2p_passed"), ("new", "f2p_total"), ("p2p", "p2p_passed"),
                     ("old", "p2p_total"), ("reward", "reward")):
        require(int(row[col]) == score[key], f"wrong {key}")


def check(table, pattern, count):
    with (EVIDENCE.parent / f"{table}.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    remaining = {row["sha256"]: row for row in rows}
    require(len(remaining) == len(rows) == count, f"missing or duplicate rows in {table}")
    for path in sorted(EVIDENCE.glob(pattern)):
        controls = []
        with gzip.open(path, "rb") as f:
            for raw in f:
                trial = json.loads(raw)
                if table == "repositories":
                    if trial["agent"] != "mu-execute":
                        expected = {"nop": 0, "oracle": 1}[trial["agent"]]
                        require(trial["valid"] and trial["rewards"]["reward"] == expected, "failed project control")
                        controls.append((trial["agent"], trial["checksum"]))
                        continue
                    require(controls == [(name, trial["checksum"]) for name in ("nop", "oracle")],
                            "missing or mismatched project controls")
                    controls.clear()
                key = hashlib.sha256(raw).hexdigest()
                require(key in remaining, f"unlisted record {path.name} {key}")
                row = remaining.pop(key)
                if table == "repositories":
                    run, revision, _ = path.name.split("-", 2)
                    require(row["run"] == run and row["git"].startswith(revision), "wrong repository peer")
                    check_project(row, trial)
                elif "outcome" in row:
                    for name, value in summary(trial, raw).items():
                        require(row[name] == ("" if value is None else str(value)), f"wrong {name} in {table}")
                    if table == "transfer":
                        require(int(row["source_count"]) == trial["source_count"], "incorrect source count")
                else:
                    check_delivery(row, trial)
        require(not controls, "project controls without an agent trial")
    require(not remaining, f"unmatched {table} rows")
    print(f"{table}: {count} records matched")


if __name__ == "__main__":
    check("paired", "*-decision.jsonl.gz", 48)
    check("checkpoint", "*-checkpoint.jsonl.gz", 16)
    check("confirmation", "51037193869-confirmation.jsonl.gz", 16)
    check("transfer", "*-transfer.jsonl.gz", 8)
    check("boundary", "*-boundary.jsonl.gz", 6)
    check("continuation", "*-handoff-*.jsonl.gz", 66)
    check("pi", "pi.jsonl.gz", 12)
    check("pi-transfer", "*-pi-larger.jsonl.gz", 3)
    check("presentation", "*-presentation.jsonl.gz", 32)
    check("unchanged", "*-unchanged.jsonl.gz", 16)
    check("regression", "*-regression.jsonl.gz", 4)
    check("factors", "*-factor.jsonl.gz", 16)
    check("state", "*-state.jsonl.gz", 36)
    check("split-short", "*-split-short.jsonl.gz", 12)
    check("split-long", "*-split-long.jsonl.gz", 12)
    check("repositories", "*-deepswe.jsonl.gz", 15)
