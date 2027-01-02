#!/usr/bin/python3 -IB
"""Deterministic Chat transport. Choose actions solely from request and tool observations."""
import json
import sys
from pathlib import Path


MIXED = ("set -e; printf 'updated\\n' >> a; printf 'updated' > b; "
         "mv from to; rm remove; : > added; printf 'changed\\n'")
CHECK = "test ! -e /proc && test ! -e /dev/ptmx && cc -Werror main.c -o /scratch/demo && /scratch/demo"


def action(name, **args):
    return name, args


def decide(body):
    messages = body["messages"]
    previous = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
    name = body["model"]
    if name == "none":
        return "No action requested."
    if name in ("read", "mixed"):
        if not previous:
            return action("read_file", path="a", offset=0, length=128)
        last = previous[-1]
        result = json.loads(last["output"])
        if last["status"] != "ok":
            return "Failed " + last["output"]
        if name == "read":
            return "Read " + result["content"]
        if result.get("stdout") == "changed\n":
            return "Changes observed"
        if result.get("content") == "user\n":
            return action("bash", cwd=".", command=MIXED)
        return "Unexpected initial content"
    if name in ("cancel", "crash"):
        return action("bash", cwd=".", command="sleep 60")
    full = name == "build"
    program = (Path(__file__).parent / "build.sh").read_text() if full else CHECK
    if not previous:
        return action("bash", cwd=".", command=program)
    last = previous[-1]
    result = json.loads(last["output"])
    if result.get("applied"):
        return action("bash", cwd=".", command=program)
    if last["status"] == "error":
        error = result.get("stderr", "")
        if full and "redefined" in error and "MU_TEST_TMP" in error:
            return action("read_file", path="tests/check.h", offset=0, length=2048)
        if not full and "undeclared" in error and "broken" in error:
            return action("apply_edits", path="main.c", edits=[dict(old_text="broken", new_text="0")])
        return "Failed " + last["output"]
    if full and "#ifdef __APPLE__" in result.get("content", "") and "#ifndef MU_TEST_TMP" not in result["content"]:
        return action("apply_edits", path="tests/check.h", edits=[
            dict(old_text="#ifdef __APPLE__", new_text="#ifndef MU_TEST_TMP\n#ifdef __APPLE__"),
            dict(old_text="#endif\n\n/* Unlike", new_text="#endif\n#endif\n\n/* Unlike")])
    if result.get("exit_code") == 0 and result.get("stdout") == ("verified\n" if full else "ok\n"):
        return "Build observed"
    return "Unexpected " + last["output"]


if __name__ == "__main__":
    body = json.load(sys.stdin)
    count = len(body["messages"])
    outcome = decide(body)
    message = dict(role="assistant", content=None)
    if isinstance(outcome, tuple):
        name, args = outcome
        message["tool_calls"] = [dict(type="function", id="call" + str(count),
                                      function=dict(name=name, arguments=json.dumps(args)))]
    else:
        message["content"] = outcome
    choice = dict(index=0, message=message, finish_reason="stop" if message["content"] else "tool_calls")
    print(json.dumps(dict(id="msg" + str(count), choices=[choice]), separators=(",", ":")))
