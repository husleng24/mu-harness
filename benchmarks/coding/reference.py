"""Same single-invocation public tasks and grader using a separate CLI."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from run import (CASES, TASK, compact, complete, container, grade_files, hosted_reader,
                 interact, propose, put, require, split_reply, tool_calls)


def adapt(text, turn):
    progress, body = split_reply(text)
    batch = tool_calls(body)
    if not batch:
        return dict(role="assistant", content=text)
    return dict(role="assistant", content=progress or None, tool_calls=[
        dict(type="function", id=f"c{turn}_{i}", function=dict(name=c["name"], arguments=compact(c["arguments"])))
        for i, c in enumerate(batch)])


def prompt(body, template):
    messages = body["messages"]
    for m in messages:
        # Chat permits a null body on a tool-only assistant turn. The Qwen
        # template expects the empty string, as in the existing Harbor peer.
        if m.get("tool_calls") and m.get("content") is None:
            m["content"] = ""
        if isinstance(m.get("content"), list):
            require(all(t["type"] == "text" for t in m["content"]), "non-text project")
            m["content"] = "".join(t["text"] for t in m["content"])
        for t in m.get("tool_calls", []):
            f = t["function"]
            if isinstance(f["arguments"], str):
                f["arguments"] = json.loads(f["arguments"])
    return template.render(messages=messages, tools=body["tools"], add_generation_prompt=True, enable_thinking=False)


def trial(index, reader=None, plan=None):
    case = CASES[index - 1]
    if reader:
        reader[0].reset()

    def decide(body, turn):
        require(turn < 14 and body["model"] == "local", "invalid dispatch")
        if reader:
            print("project", index, "request", turn + 1, flush=True)
        if turn == 0:
            require(set(t["function"]["name"] for t in body["tools"]) ==
                    {"read", "edit", "write", "find", "ls", "grep", "bash"}, "missing native tool")
            require("python3 -B check.py" in compact(body["messages"]), "project instructions missing")
        if plan:
            if turn and plan[turn-1].startswith('<tool_call>'):
                require(body["messages"][-1]["role"] == "tool", "missing tool feedback")
            return {"text": plan[turn]}, None
        return complete(reader[0], prompt(body, reader[2]), turn)

    with TemporaryDirectory() as root:
        work = put(root, case.files())
        base = container(work, True)
        cmd = base[:-1] + ["--tmpfs", "/tmp:rw,noexec,nosuid,nodev,mode=1777,size=64m", "-e", "HOME=/tmp",
                            "coding-peer", "/usr/bin/node", "/ref/peer.mjs", case.description + TASK]
        result = interact(cmd, decide, False, encode=adapt)
        require(result["error"] != "peer_closed", "client closed before reply: " + result["diagnostic"][-1800:])
        require(result["trace"] and result["exit"] in (0, 1), result["diagnostic"][-2500:])
        grade = grade_files(work, case)
    events = [json.loads(line.removeprefix("audit ")) for line in result["diagnostic"].splitlines()
              if line.startswith("audit ")]
    reads = {e["path"] for e in events if e["name"] == "read" and e["status"] == "ok"}
    wrote = [i for i, e in enumerate(events) if e.get("applied") is True]
    checks = [i for i, e in enumerate(events) if e["name"] == "bash"]
    verified = bool(wrote and checks and checks[-1] > wrote[-1] and events[checks[-1]]["status"] == "ok")
    normal = result["exit"] == 0 and not result["error"] and bool(result["answer"])
    denied = sum(e["status"] == "denied" for e in events)
    correct = grade["public"] and grade["hidden"] and grade["scope"]
    return dict(case=index, arm="pi", runs=[result], observed=events, **grade, verified=verified, normal=normal,
                correct=correct, located=all("/work/" + path in reads for path, _, _ in case.fixes),
                denials=denied, writes=len(wrote), checks=len(checks), passed=correct and verified and normal and not denied)


def controls():
    source, old, new = CASES[0].fixes[0]
    inspect = propose("read", dict(path=source))
    modify = propose("edit", dict(path=source, edits=[dict(oldText=old, newText=new)]))
    check = propose("bash", dict(command="python3 -B check.py"))
    plan = [propose("ls", dict(path=".")), propose("find", dict(pattern="**/*.py")),
            propose("grep", dict(pattern="allowed")), inspect, modify, check, "Verified"]
    row = trial(1, plan=plan)
    require(row["passed"] and row["located"] and len(row["observed"]) == 6 and
            all(e["status"] == "ok" for e in row["observed"]), str(row)[-3800:])
    denied = [propose("bash", dict(command="pwd")), propose("write", dict(path="check.py", content="test"))]
    row = trial(1, plan=[inspect, modify, check, *denied, "Done"])
    require(row["correct"] and row["denials"] == 2 and not row["passed"], str(row)[-3800:])
    row = trial(1, plan=[inspect, modify, "Done"])
    require(row["correct"] and not row["verified"] and not row["passed"], str(row)[-3800:])
    for i in (9, 10, 11):
        steps = [propose("read", dict(path="check.py"))]
        for path, old, new in CASES[i-1].fixes:
            steps.append(propose("read", dict(path=path)))
            steps.append(propose("edit", dict(path=path, edits=[dict(oldText=old, newText=new)])))
        row = trial(i, plan=steps + [check, "Verified"])
        require(row["passed"] and row["located"] and row["writes"] == len(CASES[i-1].fixes),
                "missing actual edits: " + str(row)[-2800:])
    attempt = propose("write", dict(path="src/unknown.py", content="test"))
    row = trial(9, plan=[attempt, "Stopped"])
    require(row["denials"] == 1 and row["changed"] == [] and not row["passed"], "created a new module")
    row = trial(9, plan=[propose("read", dict(path="src/account_index.py")),
                         propose("write", dict(path="src/account_index.py", content="changed")), "Stopped"])
    require(row["writes"] == 1 and row["changed"] == ["src/account_index.py"] and not row["scope"]
            and not row["passed"], "unexpected handling of an unrelated module")
    print("Pi transfer, actual changes, rejected creation and unverified controls checked")


if __name__ == "__main__":
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
            "hosted only")
    if sys.argv[1] == "controls":
        controls()
    else:
        size, *ids = sys.argv[1:]
        reader = hosted_reader(size)
        for i in map(int, ids):
            require(size == "14B" and i in (9, 10, 11), "single launch only")
            row = trial(i, reader=reader)
            row.update(case=f"T{i-8}", model=reader[1], source_count=CASES[i-1].modules,
                       git=Path("results/candidate.sha").read_text().strip(), client="Pi 1.10.0")
            Path(f"results/{size}-{i}-pi.json").write_text(compact(row) + "\n")
            print(size, i, row["passed"], flush=True)
