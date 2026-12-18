"""Only vary how a real rejection is presented. Never manufacture a tool success."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from check_long import reply, read_file
from local_agent import CONTEXT, MODEL, load_reader, predict
from resume import workspace, matches

GUIDE = {
    "directory": "find_paths rejected before execution. Use '.' for root or a visible workspace-relative directory without empty, '.' or '..' components.",
    "pattern": "find_paths rejected before execution. Put the directory in directory. Use a basename pattern with no slashes except an optional leading '**/'.",
    "no_match": "Read the current file and copy a unique exact span into old_text, preserving spaces and line breaks.",
    "multiple_matches": "Include more surrounding text in old_text to identify one match. Preserve that context in new_text.",
}


def fixture(ident, case, pair):
    folder, suffix, word = ("src", "key", "HYACINTH") if pair == 0 else ("lib", "cfg", "MERIDIAN")
    target = f"{folder}/component/value.{suffix}"
    pattern = "**/*." + suffix
    edit = case in ("no_match", "multiple_matches")
    if edit:
        target = "service.conf"
        original = ("name=api\nrelease = OLD\nworkers=2\n" if case == "no_match" else
                    "name=api\nrelease=OLD\nfallback=OLD\n")
        if pair:
            original = "unit=worker\n" + original.replace("name=api\n", "") + "ports=8\n"
        old = "release=OLD" if case == "no_match" else "OLD"
        invalid = ("edit_file", dict(path=target, old_text=old, new_text=old.replace("OLD", word)))
        task = (f"In {target}, replace only the value OLD of the release setting with {word}. "
                "Preserve all other bytes. Use only read_file and edit_file. Report the result briefly.")
        expected = original.replace("OLD", word, 1)
    else:
        task = (f"Use find_paths to locate the only .{suffix} file anywhere below {folder}. "
                "Use read_file to read it. Reply with its single word and nothing else. No other tools.")
        original = word + "\n"
        expected = word
        invalid = ("find_paths", dict(directory="./" + folder, pattern=pattern) if case == "directory" else
                   dict(directory=".", pattern=folder + "/" + pattern))
    subprocess.run(["docker", "exec", ident, "sh", "-ec",
                    'mkdir -p "$1/component" other; echo DECOY > "other/value.$2"; printf %s "$3" > "$4"',
                    "init", folder, suffix, original, target], check=True)
    if edit and (not matches(ident, original) or matches(ident, expected)):
        raise ValueError("wrong starting bytes")
    before = [read_file(target)] if edit and pair else []
    return task, before + [invalid], target, expected


def present(message, case, guide):
    observation = json.loads(message["content"])
    assert message["role"] == "tool" and observation["status"] == "error"
    original = observation["output"]
    if case in ("directory", "pattern"):
        assert original == "invalid tool or arguments"
        changed = GUIDE[case]
    else:
        report = json.loads(original)
        assert report["error"] == case and report["applied"] is False and report["change"] is None
        changed = original[:-1] + ',"hint":' + json.dumps(GUIDE[case]) + "}"
    if guide:
        # Preserve all original serialization except the selected output.
        source, replacement = (json.dumps(value) for value in (original, changed))
        assert message["content"].count(source) == 1
        message["content"] = message["content"].replace(source, replacement)
        assert json.loads(message["content"]) == dict(observation, output=changed)


def trial(reader, case, pair, guide):
    reader[0].reset()
    edit = case in ("no_match", "multiple_matches")
    allowed = {"read_file", "edit_file" if edit else "find_paths"}
    seen = set()
    turns = []
    found = read = applied = False
    answer = ""
    with workspace("build/mu-worker", "unused", 6) as ident:
        task, prefix, target, expected = fixture(ident, case, pair)
        argv = ["docker", "exec", "-i", ident, "/tmp/worker", "--isolated-harbor", MODEL, "--checkpoint", task]
        with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
            try:
                for i, line in enumerate(proc.stdout):
                    packet = json.loads(line)
                    if "dispatches" in packet:
                        assert turns and packet["dispatches"] == i and proc.wait(timeout=10) == 0
                        stop = "complete"
                        break
                    if i < len(prefix):
                        proc.stdin.write(reply(i, prefix[i]))
                        proc.stdin.flush()
                        continue
                    messages = packet["messages"]
                    if i == len(prefix):
                        start = hashlib.sha256(line.encode()).hexdigest()
                        failure = len(messages) - 1
                    else:
                        calls = turns[-1]["calls"]
                        outcomes = [json.loads(m["content"]) for m in messages[-len(calls):]]
                        turns[-1]["statuses"] = [o["status"] for o in outcomes]
                        for tool, o in zip(calls, outcomes, strict=True):
                            if o["status"] != "ok":
                                continue
                            data = json.loads(o["output"])
                            if tool == "find_paths":
                                found |= data["complete"] and any(h["path"] == target for h in data["matches"])
                            if tool == "read_file":
                                read |= found and data["path"] == target and data["content"].strip() == expected
                            if tool == "edit_file":
                                applied |= data["applied"] is True
                    if len(turns) == 4:
                        stop = "budget"
                        break
                    present(messages[failure], case, guide)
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
                    old_tool, old_args = prefix[-1]
                    row["same"] = any(c["function"]["name"] == old_tool and
                                      json.loads(c["function"]["arguments"]) == old_args
                                      for c in proposal.get("tool_calls", []))
                    proc.stdin.write(json.dumps(response) + "\n")
                    proc.stdin.flush()
                else:
                    raise ValueError("missing worker result")
            finally:
                proc.stdin.close()
                if proc.poll() is None:
                    proc.wait(timeout=10)
        correct = matches(ident, expected) if edit else answer == expected
    evidence = applied if edit else found and read
    return dict(case=case, pair=pair, guide=guide, start=start, turns=turns, correct=correct,
                evidence=evidence, stop=stop, passed=correct and evidence and stop == "complete")


if __name__ == "__main__":
    case = sys.argv[1]
    if not __debug__ or case not in GUIDE:
        raise ValueError("invalid run")
    reader = load_reader(Path(os.environ["MU_LOCAL_GGUF"]), CONTEXT)
    assert reader[1] == MODEL
    with Path("results/recovery.jsonl").open("x") as stream:
        for pair in (0, 1):
            a, b = [trial(reader, case, pair, guide) for guide in ((False, True) if not pair else (True, False))]
            assert a["start"] == b["start"] and a["turns"][0]["prompt"] != b["turns"][0]["prompt"]
            for result in (a, b):
                print(json.dumps(result), file=stream, flush=True)
                print(case, pair, result["guide"], result["passed"], result["stop"], flush=True)
