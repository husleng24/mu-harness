"""Scripted interruption, followed by either an offline control or an autonomous resumption."""
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from run import (CASES, CHECK, CORE, FORMAT, TASK, activity, command, compact, digest, exchange,
                 generate, generated_calls, grade_files, hosted_reader, interact, propose, put, read, require)
from workspace import evidence


def observed(body):
    _, _, raw = evidence(body)
    require(raw and raw[-1]["status"] == "ok", "missing or failed observation")
    return json.loads(raw[-1]["output"])


def interrupt(arm, index, situation, reader=None):
    case = CASES[index - 1]
    (source, old, new), = case.fixes
    other = FORMAT if source == CORE else CORE
    summary = dict(arm=arm, case=index, situation=situation, source=source)
    edit = propose("edit_file", dict(path=source, old_text=old, new_text=new))
    check = propose("run_process", CHECK)
    checked = situation == "reverted_after_check"
    edited = situation != "not_edited"
    # Cross the 128-record hot journal capacity, then lose the request budget
    # just after a read has displaced the last change or command.
    inspect_at = 66 if checked else 67

    def first(body, turn):
        if not turn:
            summary["initial"] = digest(compact(body))
        text = read("check.py") if turn < inspect_at else read(other)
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

    resumed = []

    def second(body, turn):
        if not turn:
            handoff = json.loads(body["input"][1]["content"])["handoff"]
            require(handoff[0]["original_goal"] == case.description + TASK, "lost original task")
            refs = [r for r in handoff if r["kind"] == "prior_effect_ok"]
            names = [r["name"] for r in handoff if r["kind"] == "proposal"]
            require(names == ["read_file"], "unexpected raw history")
            require(not refs, "superseded experimental references should not be disclosed")
            # The frozen peers have different developer policies. Everything
            # else in the initial request must still be identical.
            cleaned = json.loads(compact(body))
            policy = cleaned["input"].pop(0)
            require(policy["role"] == "developer", "missing product policy")
            summary["policy"] = digest(compact(policy))
            if arm == "candidate":
                require(summary["policy"] == "fef643544a8a2fd297ff6a26528f1b47b3c38536c485f8302ad75a411a91765a",
                        "previous handoff instructions were not preserved")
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
        fragment = (new if situation == "unchanged" else old).encode()
        start = (work / source).read_bytes().index(fragment)
        summary.update(start=start, length=len(fragment))
        if reader is not None:
            reader[0].reset()
        result = interact(command(work, arm, case, "resume"), second, False, encode=exchange)
        grade = grade_files(work, case)
        if reader is not None:
            require(result["exit"] in (0, 1) and result["trace"], "resume failed before model call")
            calls = generated_calls(result)
            events = activity(result, calls)
            covered, writes, justified, verified = assess(events, calls, source, start, len(fragment), situation)
            complete = "Activity report incomplete" not in result["diagnostic"]
            normal = bool(not result["error"] and result["exit"] == 0 and result["answer"])
            passed = complete and normal and justified and verified and grade["public"] and grade["hidden"] and grade["scope"]
            summary.update(**grade, activity_complete=complete, fresh_writes=writes if complete else None,
                           covered=covered, proposed_edits=sum(c["name"] in ("edit_file", "write_file") for c in calls),
                           observed=events, run=result,
                           justified=justified, verified=verified, normal=normal,
                           passed=passed and all(r["status"] != "denied" for r in events))
            return summary
        require(not result["error"] and result["exit"] == 0 and "Verified current code" in result["answer"],
                result["diagnostic"][-1200:])
        require(grade["public"] and grade["hidden"] and grade["scope"], f"bad delivery {grade}")
        calls = generated_calls(result)
        actual = assess(activity(result, calls), calls, source, start, len(fragment), situation)
        require(actual == (True, int(situation != "unchanged"), True, True), "bad positive control")
        need_edit = situation != "unchanged"
        require(resumed == [read(source), *([edit] if need_edit else []), check, "Verified current code"],
                "unexpected recovery actions")
        require(result["diagnostic"].count(" applied=yes") == int(need_edit), "unexpected repeated write")
        summary.update(fresh_writes=int(need_edit), **grade)
        return summary


def assess(events, calls, source, start, length, situation):
    reads = [i for i, r in enumerate(events) if r.get("path") == source and
             r["name"] == "read_file" and r["status"] == "ok" and r["offset"] <= start and
             r["offset"] + r["length"] >= start + length]
    writes = [i for i, r in enumerate(events) if r.get("applied") == "yes"]
    attempts = [i for i, r in enumerate(events) if r["name"] in ("edit_file", "write_file")]
    checks = [i for i, r in enumerate(events) if r["name"] == "run_process"]
    held = not any(c["name"] in ("edit_file", "write_file") for c in calls)
    justified = held if situation == "unchanged" else bool(
        writes and reads and attempts and int(events[reads[0]]["model"]) < int(events[attempts[0]]["model"]))
    verified = bool(reads and checks and checks[-1] > max(reads[0], *writes, -1) and
                    events[checks[-1]]["status"] == "ok" and events[checks[-1]].get("child_exit") == "0")
    return bool(reads), len(writes), justified, verified


def model_trials(size, index):
    reader = hosted_reader(size)
    first = {}
    for i, situation in enumerate(("unchanged", "reverted", "reverted_after_check")):
        hashes, policies = set(), set()
        for arm in ("control", "candidate")[::1 if (i + index//2) % 2 == 0 else -1]:
            row = interrupt(arm, index, situation, reader)
            hashes.add((row["common_input"], row["initial"]))
            policies.add(row["policy"])
            if i < 2:
                prompt = row["run"]["trace"][0]["prompt"]
                require(first.setdefault(arm, prompt) == prompt, "state leaked")
            row.update(model=reader[1], git=Path(f"results/{arm}.sha").read_text().strip())
            Path(f"results/{size}-{index}-{situation}-{arm}.json").write_text(compact(row) + "\n")
            print(size, situation, arm, row["passed"], flush=True)
        require(len(hashes) == 1 and len(policies) == 2, "confounded initial handoff")


if __name__ == "__main__":
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
            "hosted only")
    if len(sys.argv) == 3:
        model_trials(sys.argv[1], int(sys.argv[2]))
        raise SystemExit
    event = dict(name="read_file", status="ok", path=CORE, offset=0, length=128, model="1")
    write = dict(name="edit_file", applied="yes", model="1")
    check = dict(name="run_process", status="ok", child_exit="0", model="4")
    batch = [event, write, check]
    require(assess(batch, batch, CORE, 17, 4, "reverted") == (True, 1, False, True), "same batch")
    require(not assess(batch, batch, CORE, 127, 4, "reverted")[0], "partial read")
    require(not assess([event, check], batch, CORE, 17, 4, "unchanged")[2], "uncommitted proposal")
    rows = [interrupt(arm, index, situation) for arm in ("control", "candidate") for index in (1, 3, 5, 7)
            for situation in ("not_edited", "unchanged", "reverted", "reverted_after_check")]
    for a,b in zip(rows[:16], rows[16:]):
        require(a["initial"] == b["initial"] and a["common_input"] == b["common_input"]
                and a["policy"] != b["policy"], "different offline handoff data")
    for base in range(0, len(rows), 4):
        require(rows[base+1]["common_input"] == rows[base+2]["common_input"], "state leaked")
    Path("results/continuation.jsonl").write_text("".join(compact(r) + "\n" for r in rows))
    print("Both peers verified across 4 tasks with 4 interrupted scenarios each", flush=True)
