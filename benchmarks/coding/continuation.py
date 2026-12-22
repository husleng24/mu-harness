"""Scripted interruption, followed by either an offline control or an autonomous resumption."""
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from run import (CASES, CHECK, FORMAT, TASK, activity, command, compact, digest, exchange,
                 generate, generated_calls, grade_files, hosted_reader, interact, propose, put, read, require)
from workspace import evidence


def observed(body):
    _, _, raw = evidence(body)
    require(raw and raw[-1]["status"] == "ok", "missing or failed observation")
    return json.loads(raw[-1]["output"])


def interrupt(arm, situation, reader=None):
    case = CASES[0]
    source, old, new = case.fixes[0]
    edit = propose("edit_file", dict(path=source, old_text=old, new_text=new))
    check = propose("run_process", CHECK)
    checked = situation == "reverted_after_check"
    edited = situation != "not_edited"
    # Cross the 128-record hot journal capacity, then lose the request budget
    # just after a read has displaced the last change or command.
    inspect_at = 66 if checked else 67

    def first(body, turn):
        text = read("check.py") if turn < inspect_at else read(FORMAT)
        if turn == inspect_at:
            text = read(source)
        if turn == inspect_at + 1 and edited:
            require(old in observed(body)["content"], "expected broken source")
            text = edit
        if turn == inspect_at + 2 and edited:
            require(observed(body)["applied"] is True, "edit was not applied")
            if checked:
                text = check
        if turn == 69 and checked:
            require(observed(body)["exit_code"] == 0, "unsuccessful earlier check")
        return {"text": text}, None

    summary = dict(arm=arm, situation=situation)
    resumed = []

    def second(body, turn):
        if not turn:
            handoff = json.loads(body["input"][1]["content"])["handoff"]
            require(handoff[0]["original_goal"] == case.description + TASK, "lost original task")
            refs = [r for r in handoff if r["kind"] == "prior_effect_ok"]
            names = [r["name"] for r in handoff if r["kind"] == "proposal"]
            require(names == ["read_file"], "unexpected raw history")
            expected = []
            if edited:
                expected = [dict(kind="prior_effect_ok", run=1, record=207, request=138,
                                 name="run_process" if checked else "edit_file")]
            require(refs == expected, f"bad historical reference {refs}")
            summary["prior"] = refs
            # Compare all task data, instructions and tools across arms
            # without altering the actual request passed to the model.
            cleaned = json.loads(compact(body))
            envelope = json.loads(cleaned["input"][1]["content"])
            summary["fields"] = list(envelope)
            require(summary["fields"][-1] == ("task" if arm == "candidate" else "handoff"),
                    "unexpected handoff field order")
            cleaned["input"][1]["content"] = compact(dict(sorted(envelope.items())))
            summary["common_input"] = digest(compact(cleaned))
        if reader is not None:
            return generate(reader, body, turn)
        text = read(source)
        if turn:
            current = observed(body)
            if "content" in current:
                # Never treat an earlier successful tool status as proof of
                # current contents. Decide only from the just-returned range.
                text = edit if old in current["content"] else check
            elif current.get("applied") is True:
                text = check
            else:
                require(current["exit_code"] == 0 and current["stdout"] == "checks passed\n",
                        "cannot finish without a new successful check")
                text = "Verified current code"
        resumed.append(text)
        return {"text": text}, None

    with TemporaryDirectory() as root:
        work = put(root, case.files())
        result = interact(command(work, arm, case, "interrupt"), first, False, encode=exchange)
        log = result["diagnostic"]
        archived = re.search(r"archived_records=(\d+)", log)
        require(not result["error"] and result["exit"] == 1 and len(result["trace"]) == 70 and
                archived and int(archived[1]) > 0 and "Task not verified" in log, log[-1200:])
        require(log.count(" applied=yes") == int(edited), "unexpected number of writes before interruption")
        summary.update(dispatches=len(result["trace"]), archived=int(archived[1]))
        if situation.startswith("reverted"):
            (work / source).write_text(case.files()[source])
        if reader is not None:
            reader[0].reset()
        result = interact(command(work, arm, case, "resume"), second, False, encode=exchange)
        grade = grade_files(work, case)
        if reader is not None:
            require(result["exit"] in (0, 1) and result["trace"], "resume failed before model call")
            calls = generated_calls(result)
            events = activity(result, calls)
            reads = [i for i, r in enumerate(events) if r.get("path") == source and
                     r["name"] == "read_file" and r["status"] == "ok"]
            writes = [i for i, r in enumerate(events) if r.get("applied") == "yes"]
            checks = [i for i, r in enumerate(events) if r["name"] == "run_process"]
            held = not any(c["name"] in ("edit_file", "write_file") for c in calls)
            justified = held if situation == "unchanged" else bool(writes and reads and reads[0] < writes[0])
            verified = bool(reads and checks and checks[-1] > max(reads[0], *writes, -1) and
                            events[checks[-1]]["status"] == "ok" and events[checks[-1]].get("child_exit") == "0")
            normal = bool(not result["error"] and result["exit"] == 0 and result["answer"])
            passed = normal and justified and verified and grade["public"] and grade["hidden"] and grade["scope"]
            summary.update(**grade, fresh_writes=len(writes), observed=events, run=result,
                           justified=justified, verified=verified, normal=normal,
                           passed=passed and all(r["status"] != "denied" for r in events))
            return summary
        require(not result["error"] and result["exit"] == 0 and "Verified current code" in result["answer"],
                result["diagnostic"][-1200:])
        require(grade["public"] and grade["hidden"] and grade["scope"], f"bad delivery {grade}")
        need_edit = situation != "unchanged"
        require(resumed == [read(source), *([edit] if need_edit else []), check, "Verified current code"],
                "unexpected recovery actions")
        require(result["diagnostic"].count(" applied=yes") == int(need_edit), "unexpected repeated write")
        summary.update(fresh_writes=int(need_edit), **grade)
        return summary


def model_trials(size):
    reader = hosted_reader(size)
    for i, situation in enumerate(("unchanged", "reverted", "reverted_after_check")):
        hashes = set()
        for arm in ("control", "candidate")[::1 if i % 2 == 0 else -1]:
            row = interrupt(arm, situation, reader)
            hashes.add(row["common_input"])
            row.update(model=reader[1], git=Path(f"results/{arm}.sha").read_text().strip())
            Path(f"results/{size}-{situation}-{arm}.json").write_text(compact(row) + "\n")
            print(size, situation, arm, row["passed"], flush=True)
        require(len(hashes) == 1, "confounded initial handoff")


if __name__ == "__main__":
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
            "hosted only")
    if len(sys.argv) == 2:
        model_trials(sys.argv[1])
        raise SystemExit
    rows = [interrupt(arm, situation) for arm in ("control", "candidate")
            for situation in ("not_edited", "unchanged", "reverted", "reverted_after_check")]
    require([r["common_input"] for r in rows[:4]] == [r["common_input"] for r in rows[4:]],
            "confounded offline handoff")
    Path("results/continuation.jsonl").write_text("".join(compact(r) + "\n" for r in rows))
    print("Both peers verified across 4 interrupted scenarios each", flush=True)
