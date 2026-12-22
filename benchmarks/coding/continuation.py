"""Scripted interruptions through two real CLI processes. No model inference."""
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from run import (CASES, CHECK, FORMAT, TASK, command, compact, exchange, grade_files,
                 interact, propose, put, read, require)
from workspace import evidence


def observed(body):
    _, _, raw = evidence(body)
    require(raw and raw[-1]["status"] == "ok", "missing or failed observation")
    return json.loads(raw[-1]["output"])


def interrupt(arm, situation):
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
            if edited and arm == "candidate":
                expected = [dict(kind="prior_effect_ok", run=1, record=207, request=138,
                                 name="run_process" if checked else "edit_file")]
            require(refs == expected, f"bad historical reference {refs}")
            summary["prior"] = refs
            text = read(source)
        else:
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
        result = interact(command(work, arm, case, "resume"), second, False, encode=exchange)
        require(not result["error"] and result["exit"] == 0 and "Verified current code" in result["answer"],
                result["diagnostic"][-1200:])
        grade = grade_files(work, case)
        require(grade["public"] and grade["hidden"] and grade["scope"], f"bad delivery {grade}")
        need_edit = situation != "unchanged"
        require(resumed == [read(source), *([edit] if need_edit else []), check, "Verified current code"],
                "unexpected recovery actions")
        require(result["diagnostic"].count(" applied=yes") == int(need_edit), "unexpected repeated write")
        summary.update(fresh_writes=int(need_edit), **grade)
        return summary


if __name__ == "__main__":
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
            "hosted only")
    rows = [interrupt(arm, situation) for arm in ("control", "candidate")
            for situation in ("not_edited", "unchanged", "reverted", "reverted_after_check")]
    Path("results/continuation.jsonl").write_text("".join(compact(r) + "\n" for r in rows))
    print("Both peers verified across 4 interrupted scenarios each", flush=True)
