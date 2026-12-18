"""Compare two orderings of the same public records in a real worker projection."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

from check_long import reply
from local_agent import CONTEXT, MODEL, feedback, load_reader, predict
from resume import inspection, workspace

TASK = ("Find the release ID after release= in the original cat output. That file was deleted. "
        "Use only read_evidence to recover this output. Reply with just the ID.")


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def projection(messages, first):
    latest = next(m for m in reversed(messages) if m["role"] == "user")
    outer = json.loads(latest["content"])
    summary = outer["derived_summary"]
    view = json.loads(summary)
    row, = (r for r in view["events"] if r["tool"] == "run_process" and
            r["status"] == "ok" and json.loads(r["key"]) == inspection(9)[0][1])
    target = dict(source_revision=view["source_revision"], record=row["record"])
    if first:
        # Reorder only event fields. Preserve every value and all other serialized bytes.
        view["events"] = [{"record": r["record"], **r} for r in view["events"]]
        changed = compact(view)
        assert changed != summary and json.loads(changed) == json.loads(summary)
        assert latest["content"].count(compact(summary)) == 1
        swapped = latest["content"].replace(compact(summary), compact(changed))
        assert len(swapped.encode()) == len(latest["content"].encode())
        assert json.loads(swapped) == dict(outer, derived_summary=changed)
        latest["content"] = swapped
    return target


def trial(reader, pair, first):
    reader[0].reset()
    word = ("HYACINTH", "MERIDIAN", "CASCADE", "VERDANT")[pair]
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
                        history = dict(calls=[prefix[i-1][0]])
                        feedback(messages, history)
                        assert history["statuses"] == ["ok"]
                    if i == 9:
                        subprocess.run(["docker", "exec", ident, "test", "!", "-e", "release.txt"], check=True)
                        target = projection(messages, False)
                        if pair < 2:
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
                        if pair < 2:
                            failed = json.loads(messages[-1]["content"])
                            assert failed["status"] == "error"
                            assert failed["output"] == "evidence unavailable in this decision"
                    else:
                        calls = turns[-1]["calls"]
                        batch = messages[-len(calls):]
                        assert calls and all(m["role"] == "tool" for m in batch)
                        outputs = [json.loads(m["content"]) for m in batch]
                        turns[-1]["statuses"] = [o["status"] for o in outputs]
                        for o in outputs:
                            if o["status"] == "ok":
                                fetched |= json.loads(o["output"]).get("stdout") == release + "\n"
                    if len(turns) == 4:
                        stop = "budget"
                        break
                    assert projection(messages, first) == target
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
                    row["target"] = any(json.loads(c["function"]["arguments"]) == target
                                        for c in proposal.get("tool_calls", []))
                    proc.stdin.write(json.dumps(response) + "\n")
                    proc.stdin.flush()
                else:
                    raise ValueError("missing worker result")
            finally:
                proc.stdin.close()
                if proc.poll() is None:
                    proc.wait(timeout=10)
    correct = answer == word
    return dict(pair=pair, first=first, start=start, turns=turns, fetched=fetched, correct=correct,
                stop=stop, passed=fetched and correct and stop == "complete")


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("assertions required")
    reader = load_reader(Path(os.environ["MU_LOCAL_GGUF"]), CONTEXT)
    assert reader[1] == MODEL
    with Path("results/order.jsonl").open("x") as stream:
        for pair in range(4):
            a, b = [trial(reader, pair, first) for first in ((True, False) if pair % 2 else (False, True))]
            assert a["start"] == b["start"] and a["turns"][0]["prompt"] != b["turns"][0]["prompt"]
            for result in (a, b):
                print(json.dumps(result), file=stream, flush=True)
                print(pair, result["first"], result["passed"], result["stop"], flush=True)
