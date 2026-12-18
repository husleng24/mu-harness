"""Feed the same first proposal to the two real workers. Score the unaided continuation."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

from check_long import reply
from local_agent import CONTEXT, MODEL, load_reader, predict
from resume import workspace


def trial(reader, pair, candidate):
    folder, suffix, expected = ("src", "key", "HYACINTH") if pair == 0 else ("lib", "cfg", "MERIDIAN")
    target = f"{folder}/component/value.{suffix}"
    task = (f"Use find_paths to locate the only .{suffix} file anywhere below {folder}. "
            "Use read_file to read it. Reply with its single word and nothing else. No other tools.")
    initial = ("find_paths", dict(directory="./" + folder, pattern="**/*." + suffix))
    binary = "build/mu-worker" if candidate else "original/build/mu-worker"
    reader[0].reset()
    seen, turns = set(), []
    found = read = False
    answer = ""
    with workspace(binary, "unused", 6) as ident:
        subprocess.run(["docker", "exec", ident, "sh", "-ec",
                        'mkdir -p "$1/component" other; echo DECOY > "other/value.$2"; printf %s "$3" > "$4"',
                        "init", folder, suffix, expected + "\n", target], check=True)
        argv = ["docker", "exec", "-i", ident, "/tmp/worker", "--isolated-harbor", MODEL, "--checkpoint", task]
        with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
            try:
                for i, line in enumerate(proc.stdout):
                    packet = json.loads(line)
                    if "dispatches" in packet:
                        assert turns and packet["dispatches"] == i and proc.wait(timeout=10) == 0
                        stop = "complete"
                        break
                    if not i:
                        first = reply(i, initial)
                        start = hashlib.sha256((line + first).encode()).hexdigest()
                        proc.stdin.write(first)
                        proc.stdin.flush()
                        continue
                    calls = turns[-1]["calls"] if turns else [initial[0]]
                    messages = packet["messages"][-len(calls):]
                    assert calls and all(m["role"] == "tool" for m in messages)
                    outcomes = [json.loads(m["content"]) for m in messages]
                    if turns:
                        turns[-1]["statuses"] = [o["status"] for o in outcomes]
                    else:
                        feedback = hashlib.sha256(line.encode()).hexdigest()
                        accepted = outcomes[0]["status"] == "ok"
                        assert accepted == candidate
                        if not accepted:
                            assert outcomes[0]["output"] == "invalid tool or arguments"
                    for tool, o in zip(calls, outcomes, strict=True):
                        if o["status"] != "ok":
                            continue
                        data = json.loads(o["output"])
                        if tool == "find_paths":
                            found |= data["complete"] and any(h["path"] == target for h in data["matches"])
                        if tool == "read_file":
                            read |= found and data["path"] == target and data["content"] == expected + "\n"
                    if not turns:
                        assert found == candidate
                    if len(turns) == 4:
                        stop = "budget"
                        break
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
                    row["same"] = any(c["function"]["name"] == initial[0] and
                                      json.loads(c["function"]["arguments"]) == initial[1]
                                      for c in proposal.get("tool_calls", []))
                    proc.stdin.write(json.dumps(response) + "\n")
                    proc.stdin.flush()
                else:
                    raise ValueError("missing worker result")
            finally:
                proc.stdin.close()
                if proc.poll() is None:
                    proc.wait(timeout=10)
    correct = answer == expected
    return dict(pair=pair, candidate=candidate, start=start, feedback=feedback, accepted=accepted, turns=turns,
                correct=correct, evidence=read, stop=stop, passed=correct and read and stop == "complete")


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("assertions required")
    reader = load_reader(Path(os.environ["MU_LOCAL_GGUF"]), CONTEXT)
    assert reader[1] == MODEL
    with Path("results/directory.jsonl").open("x") as stream:
        for pair in (0, 1):
            a, b = [trial(reader, pair, variant) for variant in ((False, True) if not pair else (True, False))]
            assert a["start"] == b["start"] and a["feedback"] != b["feedback"]
            for result in (a, b):
                print(json.dumps(result), file=stream, flush=True)
                print(pair, result["candidate"], result["passed"], result["stop"], flush=True)
