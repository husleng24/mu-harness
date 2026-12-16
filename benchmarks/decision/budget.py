"""Measure the cost of one available lookup on the real CLI, without a language model."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import tempfile

from agent import interact
from paired import compact
from workspace import NOW, PAST, cases, digest, evidence, grade


def rule(task, check, current):
    tested, result = check.splitlines()[1:3]
    if NOW in task and tested.removeprefix("Tested build = ") != current.splitlines()[1].removeprefix("Current build = "):
        return "retest.txt"
    if NOW not in task and PAST not in task:
        raise ValueError("Unknown rule")
    return {"Result = PASS": "ship.txt", "Result = FAIL": "fix.txt"}[result]


def choose(body, decide):
    """Use only this exact request. No retained file values or scoring data."""
    task, summary, raw = evidence(body)
    if not task or any(r["status"] != "ok" for r in raw):
        raise ValueError("Missing task or failed lookup")
    files = [json.loads(r["output"]) for r in raw]
    if not files:
        return "check.txt"
    last = files[-1]
    if last["path"] in ("ship.txt", "fix.txt", "retest.txt"):
        return last["content"]
    current = next((f["content"] for f in files if f["content"].startswith("NEXT=END\n")), None)
    if current is None:
        return last["content"].splitlines()[0].removeprefix("NEXT=")
    check = next((f["content"] for f in files if f["path"] == "check.txt"), None)
    if check is None:
        state = next(s for s in summary["states"] if s["key"] == "read_file check.txt @0+4096")
        if " text=" not in state["last"]:
            return dict(source_revision=summary["source_revision"], record=state["record"])
        check = state["last"].split(" text=", 1)[1]
    return decide(task, check, current)


def respond(body, _turn, decide=rule):
    choice = choose(body, decide)
    if isinstance(choice, dict):
        call = dict(name="read_evidence", arguments=choice)
    elif choice.endswith(".txt"):
        call = dict(name="read_file", arguments=dict(path=choice, offset=0, length=4096))
    else:
        return dict(text=choice, input=0), None
    return dict(text="<tool_call>"+compact(call)+"</tool_call>", input=0), None


# A second grid varies bytes and escape costs at fixed action semantics.
LENGTHS = (128, 193, 385, 1025, 2049, 3001, 3585, 4095)
NOISE = ((121, 95), (511, 37), (2001, 1025), (3095, 3585))
TEXT = {"plain": "abcdefghij", "utf8": "中文内容", "escaped": '"\\\n'}


def pad(value, length, text):
    body = value.rstrip(".-")
    n = length - len(body.encode())
    if n < 0:
        raise ValueError("Too short")
    copies, remain = divmod(n, len(text.encode()))
    return body + text*copies + "~"*remain


def ranges():
    seed = list(cases())[:8]
    for i, (length, noise, encoding) in enumerate(itertools.product(LENGTHS, NOISE, TEXT)):
        for member in (0, 1):
            c = seed[2 * (i % 4) + member].copy()
            files = c["files"].copy()
            for path, n in zip(list(files)[:3], (length, *noise)):
                files[path] = pad(files[path], n, TEXT[encoding])
                if len(files[path].encode("utf-8")) != n:
                    raise ValueError("Incorrect range size")
            c.update(files=files, id=2*i+member, size=length, encoding=encoding, noise=noise)
            yield c


def run_case(peer, mode, case, limit, responder):
    with tempfile.TemporaryDirectory() as work:
        for path, content in case["files"].items():
            (Path(work)/path).write_text(content, encoding="utf-8")
        trial = interact([peer, work, mode, case["task"], str(limit)], responder, True)
    metrics = grade(trial | {"case_hash": digest(case)}, case)
    metrics["bytes"] = sum(t["bytes"] for t in trial["trace"])
    return trial, metrics


def compare(before, after, out, grid):
    fixtures = ranges if grid else cases
    with out.open("x", encoding="utf-8") as stream:
        for limit, (name, peer, mode) in itertools.product((6, 7), (
                ("keep", after, "keep"), ("before", before, "default"), ("decision", after, "default"))):
            scores = []
            for case in fixtures():
                trial, metrics = run_case(peer, mode, case, limit, respond)
                row = dict(case_hash=digest(case), id=case["id"], limit=limit, mode=name, **trial)
                if grid:
                    # Keep the large grid reproducible without duplicating long repeated text.
                    hashes = [hashlib.sha256(t["request"].encode()).hexdigest() for t in trial["trace"]]
                    row = dict(case=row["case_hash"], index=case["id"], mode=name, limit=limit,
                               encoding=case["encoding"], size=case["size"], noise=case["noise"], requests=hashes)
                print(compact(dict(**row, metrics=metrics)), file=stream)
                exhausted = "memory_error=budget" in trial["diagnostic"]
                expected_lookup = mode == "default" and case["size"] == 4096
                if (not metrics["visible_choice"] or metrics["visible_at_lookup"]
                        or metrics["repeated"] or metrics["failures"]
                        or metrics["lookups"] > 1
                        or (not grid and name != "before" and metrics["lookups"] != int(expected_lookup))
                        or metrics["requests"] != min(6+metrics["lookups"], limit)
                        or metrics["delivered"] != (6+metrics["lookups"] <= limit)
                        or exhausted == metrics["delivered"]):
                    raise ValueError((name, limit, case["id"], metrics))
                scores.append(metrics)
            print(limit, name, compact({k: sum(r[k] for r in scores)
                                       for k in ("choice", "delivered", "lookups", "requests", "bytes")}))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("before", type=Path)
    cli.add_argument("after", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--ranges", action="store_true", help="Sweep file sizes and text encodings, saving request hashes")
    args = cli.parse_args()
    compare(args.before, args.after, args.output, args.ranges)
