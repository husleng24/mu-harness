"""Repeat only already public record IDs on an unsuccessful authorized lookup."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

from check_long import reply
from local_agent import CONTEXT, MODEL, feedback, load_reader, predict
from resume import inspection, workspace

TASK = (
    "Find the release ID after release= in the original cat output. That file was deleted. "
    "Use only read_evidence to recover this output. Reply with just the ID."
)


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def projection(messages):
    latest = next(m for m in reversed(messages) if m["role"] == "user")
    outer = json.loads(latest["content"])
    summary = outer["derived_summary"]
    view = json.loads(summary)
    (row,) = (
        r
        for r in view["events"]
        if r["tool"] == "run_process" and r["status"] == "ok" and json.loads(r["key"]) == inspection(9)[0][1]
    )
    target = {"source_revision": view["source_revision"], "record": row["record"]}
    # No values, record metadata or rejected arguments enter the index.
    record_ids = sorted({r["record"] for key in ("events", "states") for r in view[key]})
    assert target["record"] in record_ids
    return target, record_ids


def show_index(messages, seed, revision, records):
    # The same failure stays native throughout this four-turn continuation.
    message = messages[seed]
    assert message["role"] == "tool"
    result = json.loads(message["content"])
    assert result["status"] == "error" and result["output"] == "evidence unavailable in this decision"
    result["output"] = compact(
        {"error": result["output"], "source_revision": revision, "available_records": records}
    )
    message["content"] = compact(result)


def trial(reader, pair, indexed):
    reader[0].reset()
    word = ("HYACINTH", "MERIDIAN")[pair]
    seen, turns = set(), []
    fetched = False
    answer = ""
    release = "release=" + word + "\n" + "x" * 100
    with workspace("build/mu-worker", release, 9) as ident:
        prefix = inspection(9)
        argv = ["docker", "exec", "-i", ident, "/tmp/worker", "--isolated-harbor", MODEL, "--checkpoint", TASK]
        with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
            try:
                for i, line in enumerate(proc.stdout):
                    packet = json.loads(line)
                    if "dispatches" in packet:
                        assert turns and packet["dispatches"] == i and proc.wait(timeout=10) == 0
                        stop = "complete"
                        break
                    messages = packet["messages"]
                    if 0 < i <= 9:
                        history = {"calls": [prefix[i - 1][0]]}
                        feedback(messages, history)
                        assert history["statuses"] == ["ok"]
                    if i == 9:
                        subprocess.run(["docker", "exec", ident, "test", "!", "-e", "release.txt"], check=True)
                        target, record_ids = projection(messages)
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
                        assert word not in line
                        seed = len(messages) - 1
                        rejected = json.loads(messages[seed]["content"])
                        assert (
                            rejected["status"] == "error"
                            and rejected["output"] == "evidence unavailable in this decision"
                        )
                    else:
                        calls = turns[-1]["calls"]
                        batch = messages[-len(calls) :]
                        assert calls and all(m["role"] == "tool" for m in batch)
                        outputs = [json.loads(m["content"]) for m in batch]
                        turns[-1]["statuses"] = [o["status"] for o in outputs]
                        for o in outputs:
                            if o["status"] == "ok":
                                fetched |= json.loads(o["output"]).get("stdout") == release + "\n"
                    if len(turns) == 4:
                        stop = "budget"
                        break
                    assert projection(messages) == (target, record_ids)
                    if indexed:
                        show_index(messages, seed, target["source_revision"], record_ids)
                        if not turns:
                            assert word not in compact(packet)
                    response, row = predict(reader, packet, i, seen)
                    turns.append(row)
                    if not response:
                        stop = row["stop"]
                        break
                    if set(row["calls"]) - {"read_evidence"}:
                        stop = "other_tool"
                        break
                    proposal = response["choices"][0]["message"]
                    answer = (proposal.get("content") or "").strip()
                    row["target"] = any(
                        json.loads(c["function"]["arguments"]) == target for c in proposal.get("tool_calls", [])
                    )
                    proc.stdin.write(json.dumps(response) + "\n")
                    proc.stdin.flush()
                else:
                    raise ValueError("missing worker result")
            finally:
                proc.stdin.close()
                if proc.poll() is None:
                    proc.wait(timeout=10)
    correct = answer == word
    return {
        "pair": pair,
        "indexed": indexed,
        "options": len(record_ids),
        "start": start,
        "turns": turns,
        "fetched": fetched,
        "correct": correct,
        "stop": stop,
        "passed": fetched and correct and stop == "complete",
    }


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("assertions required")
    reader = load_reader(Path(os.environ["MU_LOCAL_GGUF"]), CONTEXT)
    assert reader[1] == MODEL
    with Path("results/reference.jsonl").open("x") as stream:
        for pair in range(2):
            a, b = [trial(reader, pair, indexed) for indexed in ((True, False) if pair % 2 else (False, True))]
            assert a["start"] == b["start"] and a["turns"][0]["prompt"] != b["turns"][0]["prompt"]
            for result in (a, b):
                print(json.dumps(result), file=stream, flush=True)
                print(pair, result["indexed"], result["passed"], result["stop"], flush=True)
