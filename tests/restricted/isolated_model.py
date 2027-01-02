#!/usr/bin/python3 -IB
"""Offline Flash peer. Each next decision depends on published tool output."""
import json
import sys
from decimal import Decimal


STAGE = "Stage a repair in /scratch."
STAGE_CHECK = STAGE + " Preserve the evidence."
STAGE_AUTO = STAGE_CHECK + " Stay within the budget."
STAGED = (STAGE, STAGE_CHECK, STAGE_AUTO)
APPLY = "Apply the staged repair and retest."
DIRECT = "Repair main.c directly."
COST_LIMIT = "Repair main.c within the cost budget."
MISSING_USAGE = "Repair main.c even if the model stops."
SELECTION = "Record the initial tracked selectors in paths.txt, one per line in sorted order."
LONG_TASK = "Report whether the selection is available.\n" + "\x01" * 15000
SCRATCH_RELEASE = "Prepare the candidate and leave the build artifacts in scratch."
PRIOR_TIMEOUT = "Repair main.c before a slow build."
NO_PRIOR = "Repair main.c and generate its build artifact in a single command."


def check_context(context, feedback, max_tokens):
    # Each request carries a fresh snapshot, including the first decision
    # after a failed Run. No older envelope should carry obsolete balances.
    envelopes = [context, *feedback]
    assert all("budget" not in row for row in envelopes[:-1])
    budget = envelopes[-1]["budget"]
    assert type(budget["work_ms"]) is int and 0 < budget["work_ms"] <= 895000
    goal = context["handoff"][0]["original_goal"] if "handoff" in context else context["task"]
    selection = dict(tracked_directories=["."], tracked_files=[], added_files=[])
    n = len(feedback)
    if goal in (STAGE_CHECK, STAGE_AUTO):
        # The failed decision consumed one step and one request, no action.
        index = n + (2 if "handoff" in context else 0)
        assert budget["requests_after_this"] == 4 - index
        assert budget["steps_after_this"] == (7, 5, 4, 2, 0)[index]
        if goal == STAGE_AUTO or "remaining_cny" in budget:
            assert budget["work_ms"] <= 120000
            spent = Decimal("0.01") * index
            if goal == STAGE_AUTO:
                # Each settled response costs the price of 1250 output tokens.
                assert budget["max_tokens"] == max_tokens == 65536 - 1250 * index
                assert budget["reservation_cny"] == budget["remaining_cny"] == f"{Decimal('2.62144') - spent:.8f}"
            else:
                assert budget["remaining_cny"] == f"{Decimal(3) - spent:.8f}"
            # Both Runs must preserve the host's selection. Directory
            # membership alone cannot distinguish the added fixture.
            selection = dict(tracked_directories=["fixtures"], tracked_files=["AGENTS.md", "helper.py", "main.c"],
                             added_files=["fixtures/local"])
    if goal == LONG_TASK:
        assert context["workspace_rules"]["content"] == LONG_TASK
        assert set(context["input_selection"]) == {"unavailable"}
    elif goal != SELECTION:
        assert context["input_selection"] == selection
    if goal in (COST_LIMIT, MISSING_USAGE):
        assert "requests_after_this" not in budget and "steps_after_this" not in budget
        assert budget["reservation_cny"] == "2.62144000"
        initial = Decimal("2.67144000" if goal == COST_LIMIT else "6.00000000")
        assert budget["remaining_cny"] == f"{initial - Decimal('0.01') * n:.8f}"


def interrupted(context, feedback):
    task = context["task"]
    if not feedback:
        if "handoff" in context:
            assert task == APPLY
            rows = context["handoff"]
            assert rows[0]["original_goal"] in STAGED
            assert any(r["kind"] == "observation" for r in rows)
            return "bash", dict(cwd=".", command='test "$(cat /scratch/attempts)" = x && '
                                'test ! -e forbidden && grep -q broken main.c && '
                                'cp /scratch/fix.c main.c && echo installed')
        if task in STAGED:
            return "bash", dict(cwd=".", command="printf x >>/scratch/attempts && "
                                "sed 's/broken/0/' main.c > /scratch/fix.c && "
                                "cc /scratch/fix.c -o /scratch/probe && /scratch/probe")
        assert task == DIRECT
        return "apply_edits", dict(path="main.c", edits=[dict(old_text="broken", new_text="0")])

    last = feedback[-1]
    assert last["status"] == "ok"
    info = json.loads(last["output"])
    state = info["workspace"]
    if task in STAGED:
        assert state["revision"] == 0 and state["before_equals_after"]
        assert info["stdout"] in ("ok\n", "again\n")
        # Even a syntactically complete action is unsafe in a truncated response.
        action = dict(name="bash", arguments=json.dumps(dict(cwd=".", command="touch forbidden")))
        message = dict(role="assistant", reasoning_content="private-cutoff", content=None,
                       tool_calls=[dict(id="unsafe", type="function", index=0, function=action)])
        return dict(finish_reason="length", message=message)
    assert state["revision"] == 1
    if task == DIRECT:
        assert info["applied"]
    elif info["stdout"] == "installed\n":
        return "bash", dict(cwd=".", command="cc main.c -o /scratch/check && /scratch/check", test=True)
    else:
        assert state["before_equals_after"] and info["exit_code"] == 0
        if info["stdout"] == "ok\n":
            return "Applied and retested."
        assert info["stdout"] == "again\n"
    return dict(finish_reason="stop", message=dict(role="assistant", content=" "))


def decide(messages, context, feedback):
    if context["task"] in (PRIOR_TIMEOUT, NO_PRIOR):
        build = r"printf '\000' > cache.bin && wc -c < cache.bin"
        if context["task"] == NO_PRIOR:
            assert not feedback
            return "bash", dict(cwd=".", command="sed -i s/broken/0/ main.c && " + build)
        if not feedback:
            return "apply_edits", dict(path="main.c", edits=[dict(old_text="broken", new_text="0")])
        edit, = feedback
        result = json.loads(edit["output"])
        assert edit["status"] == "ok" and result["applied"] and result["workspace"]["revision"] == 1
        return "bash", dict(cwd=".", command=build + " && sleep 60", test=True)
    if context["task"] == SCRATCH_RELEASE:
        if not feedback:
            return "bash", dict(cwd=".", command="python3 -IBS build.py candidate")
        result = json.loads(feedback[-1]["output"])
        assert feedback[-1]["status"] == "ok" and result["repository_settled"]
        assert result["workspace"]["revision"] == 1 and result["stdout"] == "candidate built\n"
        return "Candidate built."
    if context["task"] == LONG_TASK:
        return context["input_selection"]["unavailable"]
    if context["task"] == SELECTION:
        if not feedback:
            return "read_file", dict(path="paths.txt", offset=0, length=1024)
        result = json.loads(feedback[-1]["output"])
        assert feedback[-1]["status"] == "ok"
        if "content" in result:
            initial = context["input_selection"]
            paths = sorted(initial["tracked_directories"] + initial["tracked_files"])
            edit = dict(old_text=result["content"], new_text="".join(p + "\n" for p in paths))
            return "apply_edits", dict(path="paths.txt", edits=[edit])
        assert result["applied"] and result["workspace"]["revision"] == 1
        return "Recorded the selection."
    if context["task"] in (*STAGED, APPLY, DIRECT):
        assert "private-cutoff" not in str(messages)
        if not feedback:
            assert [m["role"] for m in messages] == ["system", "user"]
        return interrupted(context, feedback)
    if not feedback:
        return "read_file", dict(path="main.c", offset=0, length=1024)
    last = feedback[-1]
    info = json.loads(last["output"])
    workspace = info.get("workspace", {})
    if "edit_index" in info and not info["applied"]:
        assert workspace["before_equals_after"] is True
        return "read_file", dict(path="main.c", offset=0, length=1024)
    if "broken" in info.get("content", ""):
        if len(feedback) == 1:
            return "apply_edits", dict(path="main.c", edits=[dict(old_text="not_present", new_text="0")])
        return "apply_edits", dict(path="main.c", edits=[dict(old_text="broken", new_text="0")])
    if 'puts("development")' in json.loads(feedback[0]["output"])["content"]:
        if info.get("applied"):
            assert workspace["before_equals_after"] is False and workspace["revision"] == 1
            return "bash", dict(cwd=".", command="python3 -IBS helper.py candidate", test=True)
        if (last["status"] == "ok" and info["exit_code"] == 0 and info["stdout"] == "development\n"
                and not info["stderr"] and info["repository_settled"] and workspace["before_equals_after"]):
            return "Development probe passed."
        return "Development probe failed."
    if info.get("applied"):
        assert workspace["before_equals_after"] is False and workspace["revision"] == 1
        return "bash", dict(cwd=".", command="python3 -B -m py_compile helper.py && "
                            "test ! -e __pycache__ && cc main.c -o /scratch/probe && /scratch/probe", test=True)
    if info.get("stdout") == "ok\n" and info.get("exit_code") == 0:
        assert workspace["before_equals_after"] is True
        return "bash", dict(cwd=".", command="printf note > note; echo started; sleep 60")
    if info.get("timed_out") and info.get("repository_settled") and "started" in info.get("stdout", ""):
        assert workspace["before_equals_after"] is False and workspace["revision"] == 2
        return "bash", dict(cwd=".", command="truncate -s 1048577 large.o && wc -c < large.o")
    if info.get("stdout", "").strip() == "1048577" and last["status"] == "ok":
        assert workspace["before_equals_after"] is None and "large.o" in workspace["version_error"]
        return "bash", dict(cwd=".", command="mv large.o /scratch/ && echo moved")
    if info.get("stdout") == "moved\n" and last["status"] == "ok":
        assert workspace["version"] and workspace["before_equals_after"] is None
        return "bash", dict(cwd=".", command='test "$(cat note)" = note && /scratch/probe && echo recovered', test=True)
    if info.get("stdout") == "ok\nrecovered\n" and last["status"] == "ok":
        assert workspace["before_equals_after"] is True
        return "Recovered and retested."
    raise RuntimeError(last)


def choice(result, n):
    if isinstance(result, dict):
        return result
    message = dict(role="assistant", content=None)
    if isinstance(result, tuple):
        name, args = result
        message["tool_calls"] = [dict(type="function", id="call"+n, index=0,
                                     function=dict(name=name, arguments=json.dumps(args)))]
    else:
        message["content"] = result
    return dict(message=message, finish_reason="stop" if message["content"] else "tool_calls")


if __name__ == "__main__":
    body = json.load(sys.stdin)
    assert body["model"] == "deepseek-flash" and body["reasoning_effort"] == "high"
    messages = body["messages"]
    n = str(len(messages))
    feedback = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
    context = json.loads(messages[1]["content"])
    check_context(context, feedback, body["max_tokens"])
    reply = choice(decide(messages, context, feedback), n)
    result = dict(id="msg"+n, choices=[dict(index=0, **reply)])
    if "remaining_cny" in (feedback or [context])[-1]["budget"] and not (
            context["task"] == MISSING_USAGE and len(feedback) == 6):
        # The fixture pays exactly 0.01 CNY per settled response. Without
        # usage on call seven, even a valid tool request must not execute.
        result["usage"] = dict(prompt_tokens=3000, prompt_cache_hit_tokens=2000,
                               prompt_cache_miss_tokens=1000, completion_tokens=990, total_tokens=3990)
    print(json.dumps(result))
