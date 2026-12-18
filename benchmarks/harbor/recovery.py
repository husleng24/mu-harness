"""Measure two repairs after a real, isolated error. Keep tool results and authorization intact."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from check_long import read_file, reply
from local_agent import CONTEXT, MODEL, feedback, load_reader, predict
from resume import inspection, matches, workspace

EDIT = {
    "no_match": (
        "Read the current file and copy a unique exact span into old_text, preserving spaces and line breaks.",
        "Read the file. Replace the shortest unique text that needs to change. Leave surrounding spaces and newlines out of both arguments."),
    "multiple_matches": (
        "Include more surrounding text in old_text to identify one match. Preserve that context in new_text.",
        "Read the file. Include a unique part of the target line in old_text and copy that part unchanged into new_text."),
}
LOOKUP = "Use the latest mu_decision. Copy its source_revision and the record of the matching event or state. Do not use a tool call ID."


def edit_fixture(ident, case, pair, word):
    original = ("name=api\nrelease = OLD\nworkers=2\n" if case == "no_match" else
                "name=api\nrelease=OLD\nfallback=OLD\n")
    if pair:
        original = "unit=worker\n" + original.replace("name=api\n", "") + "ports=8\n"
    old = "release=OLD" if case == "no_match" else "OLD"
    invalid = ("edit_file", dict(path="service.conf", old_text=old, new_text=old.replace("OLD", word)))
    task = (f"In service.conf, replace only the value OLD of the release setting with {word}. "
            "Preserve all other bytes. Use only read_file and edit_file. Report the result briefly.")
    subprocess.run(["docker", "exec", ident, "sh", "-ec", 'printf %s "$1" > service.conf',
                    "init", original], check=True)
    expected = original.replace("OLD", word, 1)
    assert matches(ident, original) and not matches(ident, expected)
    before = [read_file("service.conf")] if pair else []
    return task, before + [invalid], original, expected


def lookup_ref(messages):
    msg = next(m for m in reversed(messages) if m["role"] == "user")
    view = json.loads(json.loads(msg["content"])["derived_summary"])
    row, = (r for r in view["events"] if r["tool"] == "run_process" and
            r["status"] == "ok" and json.loads(r["key"]) == inspection(9)[0][1])
    return dict(source_revision=view["source_revision"], record=row["record"])


def present(message, case, variant):
    obs = json.loads(message["content"])
    assert message["role"] == "tool" and obs["status"] == "error"
    old = obs["output"]
    if case == "lookup":
        assert old == "evidence unavailable in this decision"
        if not variant:
            return
        new = old + ". " + LOOKUP
    else:
        report = json.loads(old)
        assert report["error"] == case and report["applied"] is False and report["change"] is None
        new = old[:-1] + ',"hint":' + json.dumps(EDIT[case][variant]) + "}"
    assert message["content"].count(json.dumps(old)) == 1
    message["content"] = message["content"].replace(json.dumps(old), json.dumps(new))
    assert json.loads(message["content"]) == dict(obs, output=new)


def difference(ident, original, expected):
    actual = subprocess.check_output(["docker", "exec", ident, "head", "-c", "262145", "service.conf"], timeout=10)
    if actual == expected.encode():
        return "exact"
    if actual == original.encode():
        return "unchanged"
    if actual.rstrip(b"\r\n") == expected.encode().rstrip(b"\r\n"):
        return "final_newline"
    if b"".join(actual.split()) == b"".join(expected.encode().split()):
        return "whitespace"
    if expected.splitlines()[1].encode() in actual.splitlines():
        return "other_lines"
    return "wrong_target"


def trial(reader, case, pair, variant):
    reader[0].reset()
    word = ("HYACINTH", "MERIDIAN")[pair]
    lookup = case == "lookup"
    allowed = {"read_evidence"} if lookup else {"read_file", "edit_file"}
    seen, turns = set(), []
    evidence = False
    answer = ""
    release = "release=" + word + "\n" + "x" * 100
    with workspace("build/mu-worker", release if lookup else "unused", 9 if lookup else 6) as ident:
        if lookup:
            task = ("Find the release ID after release= in the original cat output. That file was deleted. "
                    "Use only read_evidence to recover this output. Reply with just the ID.")
            prefix = inspection(9)
        else:
            task, prefix, original, expected = edit_fixture(ident, case, pair, word)
        argv = ["docker", "exec", "-i", ident, "/tmp/worker", "--isolated-harbor", MODEL, "--checkpoint", task]
        with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
            try:
                for i, line in enumerate(proc.stdout):
                    packet = json.loads(line)
                    if "dispatches" in packet:
                        assert turns and packet["dispatches"] == i and proc.wait(timeout=10) == 0
                        stop = "complete"
                        break
                    messages = packet["messages"]
                    if lookup and 0 < i <= 9:
                        history = dict(calls=[prefix[i-1][0]])
                        feedback(messages, history)
                        assert history["statuses"] == ["ok"]
                    if lookup and i == 9:
                        subprocess.run(["docker", "exec", ident, "test", "!", "-e", "release.txt"], check=True)
                        assert word not in line
                        target = lookup_ref(messages)
                        wrong = target.copy()
                        wrong["record" if pair else "source_revision"] -= 1
                        assert 0 < wrong["record"] < wrong["source_revision"]
                        prefix.append(("read_evidence", wrong))
                    if i < len(prefix):
                        proc.stdin.write(reply(i, prefix[i]))
                        proc.stdin.flush()
                        continue
                    if not turns:
                        start = hashlib.sha256(line.encode()).hexdigest()
                        failure = len(messages)-1
                        if lookup:
                            assert target == lookup_ref(messages) and word not in line
                    else:
                        calls = turns[-1]["calls"]
                        batch = messages[-len(calls):]
                        assert calls and all(m["role"] == "tool" for m in batch)
                        outputs = [json.loads(m["content"]) for m in batch]
                        turns[-1]["statuses"] = [o["status"] for o in outputs]
                        for tool, o in zip(calls, outputs, strict=True):
                            if o["status"] == "ok":
                                data = json.loads(o["output"])
                                if tool == "edit_file":
                                    evidence |= data["applied"] is True
                                if tool == "read_evidence":
                                    evidence |= data.get("stdout") == release + "\n"
                    if len(turns) == 4:
                        stop = "budget"
                        break
                    present(messages[failure], case, variant)
                    response, row = predict(reader, packet, i, seen)
                    turns.append(row)
                    if not response:
                        stop = row["stop"]
                        break
                    if not allowed.issuperset(row["calls"]):
                        stop = "other_tool"
                        break
                    proposal = response["choices"][0]["message"]
                    answer = (proposal.get("content") or "").strip()
                    args = [json.loads(c["function"]["arguments"]) for c in proposal.get("tool_calls", [])]
                    row["same"] = any(a == prefix[-1][1] for a in args)
                    if lookup:
                        row["references"] = [
                            "target" if a == target else "revision" if a.get("source_revision") != target["source_revision"]
                            else "record" if a.get("record") != target["record"] else "shape" for a in args]
                    proc.stdin.write(json.dumps(response) + "\n")
                    proc.stdin.flush()
                else:
                    raise ValueError("missing worker result")
            finally:
                proc.stdin.close()
                if proc.poll() is None:
                    proc.wait(timeout=10)
        if lookup:
            diff = "exact" if answer == word else "wrong_answer"
        else:
            diff = difference(ident, original, expected)
            assert (diff == "exact") == matches(ident, expected)
    return dict(case=case, pair=pair, variant=variant, start=start, turns=turns, difference=diff,
                evidence=evidence, stop=stop, passed=diff == "exact" and evidence and stop == "complete")


if __name__ == "__main__":
    case = sys.argv[1]
    if not __debug__ or case not in (*EDIT, "lookup"):
        raise ValueError("invalid run")
    reader = load_reader(Path(os.environ["MU_LOCAL_GGUF"]), CONTEXT)
    assert reader[1] == MODEL
    with Path("results/repair.jsonl").open("x") as stream:
        for pair in (0, 1):
            a, b = [trial(reader, case, pair, v) for v in ((False, True) if not pair else (True, False))]
            assert a["start"] == b["start"] and a["turns"][0]["prompt"] != b["turns"][0]["prompt"]
            for result in (a, b):
                print(json.dumps(result), file=stream, flush=True)
                print(case, pair, result["variant"], result["passed"], result["stop"], flush=True)
