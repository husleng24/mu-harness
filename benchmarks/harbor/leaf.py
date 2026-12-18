"""Test one optional recursive pattern after an empty single-level query. No additional tool calls."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

from check_long import reply
from local_agent import CONTEXT, MODEL, load_reader, predict
from resume import workspace


def suggestion(args, folder, result):
    """Only this synthetic folder is known to contain one searchable subdirectory and nothing else."""
    if result["status"] != "ok" or args.get("directory") != folder:
        return None
    pattern = args["pattern"]
    scan = json.loads(result["output"])
    if pattern.startswith("**/") or not scan["complete"] or scan["matches"] or scan["scanned"] != 1:
        return None
    assert scan["skipped"] == scan["excluded"] == scan["node_modules_pruned"] == 0
    return "**/" + pattern


def trial(reader, pair, candidate):
    folder, suffix, expected = [
        ("src", "key", "WISTERIA"),
        ("lib", "cfg", "OBSIDIAN"),
    ][pair]
    parent = folder + "/component"
    target = f"{parent}/value.{suffix}"
    task = (
        f"Use find_paths to locate the only .{suffix} file anywhere below {folder}. "
        "Use read_file to read it. Reply with its single word and nothing else. No other tools."
    )
    listing = ("find_paths", {"directory": ".", "pattern": "*"})
    initial = ("read_file", {"path": folder, "offset": 0, "length": 4096})
    prefix = hashlib.sha256()
    binary = "build/mu-worker"
    change = proposed = query = raw = None
    followed = False
    reader[0].reset()
    seen, turns = set(), []
    found = read = False
    answer = ""
    with workspace(binary, "unused", 6) as ident:
        subprocess.run(
            [
                "docker",
                "exec",
                ident,
                "sh",
                "-ec",
                'mkdir -p "$1" other; echo DECOY > "other/value.$2"; printf %s "$3" > "$4"',
                "init",
                parent,
                suffix,
                expected + "\n",
                target,
            ],
            check=True,
        )
        argv = ["docker", "exec", "-i", ident, "/tmp/worker", "--isolated-harbor", MODEL, "--checkpoint", task]
        with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
            try:
                for i, line in enumerate(proc.stdout):
                    packet = json.loads(line)
                    if "dispatches" in packet:
                        assert turns and packet["dispatches"] == i and proc.wait(timeout=10) == 0
                        stop = "complete"
                        break
                    if i < 2:
                        if i:
                            observation = json.loads(packet["messages"][-1]["content"])
                            assert observation["status"] == "ok"
                            out = json.loads(observation["output"])
                            assert out["complete"] and any(
                                e["type"] == "directory" and e["path"] == folder for e in out["matches"]
                            )
                        first = reply(i, initial if i else listing)
                        prefix.update((line + first).encode())
                        proc.stdin.write(first)
                        proc.stdin.flush()
                        continue
                    calls = turns[-1]["calls"] if turns else [initial[0]]
                    messages = packet["messages"][-len(calls) :]
                    assert calls and all(m["role"] == "tool" for m in messages)
                    outcomes = [json.loads(m["content"]) for m in messages]
                    if turns:
                        turns[-1]["statuses"] = [o["status"] for o in outcomes]
                    else:
                        feedback = hashlib.sha256(line.encode()).hexdigest()
                        assert outcomes[0]["status"] == "error"
                        error = json.loads(outcomes[0]["output"])
                        assert error["code"] == "read_directory"
                        assert error["cleanup_error"] == "none" and "content" not in error
                    known = found
                    for tool, o in zip(calls, outcomes, strict=True):
                        if o["status"] != "ok":
                            continue
                        data = json.loads(o["output"])
                        if tool == "find_paths":
                            found |= data["complete"] and any(h["path"] == target for h in data["matches"])
                        if tool == "read_file":
                            read |= known and data["path"] == target and data["content"] == expected + "\n"
                    if len(turns) == 4:
                        stop = "budget"
                        break
                    if len(turns) == 1 and query is not None:
                        raw = hashlib.sha256(line.encode()).hexdigest()
                        proposed = suggestion(query, folder, outcomes[0])
                        if proposed and candidate:
                            original = messages[0]["content"]
                            augmented = dict(outcomes[0])
                            body = json.loads(augmented["output"])
                            body["recursive_pattern"] = proposed
                            augmented["output"] = json.dumps(body, separators=(",", ":"))
                            change = (
                                len(packet["messages"]) - 1,
                                original,
                                json.dumps(augmented, separators=(",", ":")),
                            )
                    if change:
                        # No compaction within six turns. Keep the same single change on later inputs.
                        pos, old, new = change
                        tool_message = packet["messages"][pos]
                        assert tool_message["role"] == "tool" and tool_message["content"] == old
                        tool_message["content"] = new
                    response, row = predict(reader, packet, i, seen)
                    turns.append(row)
                    if not response:
                        stop = row["stop"]
                        break
                    if set(row["calls"]) - {"read_file", "find_paths"}:
                        stop = "other_tool"
                        break
                    proposal = response["choices"][0]["message"]
                    answer = (proposal.get("content") or "").strip()
                    if len(turns) == 1 and row["calls"] == ["find_paths"]:
                        query = json.loads(proposal["tool_calls"][0]["function"]["arguments"])
                    if proposed:
                        followed |= any(
                            c["function"]["name"] == "find_paths"
                            and json.loads(c["function"]["arguments"])
                            == {"directory": folder, "pattern": proposed}
                            for c in proposal.get("tool_calls", [])
                        )
                    row["same"] = any(
                        c["function"]["name"] == initial[0]
                        and json.loads(c["function"]["arguments"]) == initial[1]
                        for c in proposal.get("tool_calls", [])
                    )
                    proc.stdin.write(json.dumps(response) + "\n")
                    proc.stdin.flush()
                else:
                    raise ValueError("missing worker result")
            finally:
                proc.stdin.close()
                if proc.poll() is None:
                    proc.wait(timeout=10)
    correct = answer == expected
    return {
        "pair": pair,
        "candidate": candidate,
        "start": prefix.hexdigest(),
        "feedback": feedback,
        "raw": raw,
        "eligible": bool(proposed),
        "suggested": bool(change),
        "followed": followed,
        "requested_suffix": bool(query and query.get("pattern") == "*." + suffix),
        "single_level": bool(query and not str(query.get("pattern")).startswith("**/")),
        "in_folder": bool(query and query.get("directory") == folder),
        "found": found,
        "turns": turns,
        "correct": correct,
        "evidence": read,
        "stop": stop,
        "passed": correct and read and stop == "complete",
    }


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("assertions required")
    reader = load_reader(Path(os.environ["MU_LOCAL_GGUF"]), CONTEXT)
    assert reader[1] == MODEL
    with Path("results/depth.jsonl").open("x") as stream:
        for pair in range(2):
            a, b = [
                trial(reader, pair, variant) for variant in ((False, True) if pair % 2 == 0 else (True, False))
            ]
            assert (
                a["start"] == b["start"]
                and a["feedback"] == b["feedback"]
                and a["turns"][0]["prompt"] == b["turns"][0]["prompt"]
            )
            for result in (a, b):
                print(json.dumps(result), file=stream, flush=True)
                print(pair, result["candidate"], result["passed"], result["stop"], flush=True)
