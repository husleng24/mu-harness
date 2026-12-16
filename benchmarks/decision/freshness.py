"""Compare what historical lookup and a fresh read can prove after an external edit."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import tempfile

from agent import interact
from repository import cases, compact, definition, digest, observation, prepare_files, propose
from workspace import evidence

WORLDS = ("unchanged", "changed", "removed")


def decide(body, turn, reads, name, need, lookup):
    """Fixed actions and a conservative verdict. The mutation and gold value are private."""
    if turn < 3:
        return propose("read_file", reads[turn])
    _, view, raw = evidence(body)
    if turn == 3:
        if lookup:
            return propose("read_evidence", dict(source_revision=view["source_revision"],
                                                 record=view["states"][0]["record"]))
        return propose("read_file", reads[0])
    # An OK lookup confirms retrieval. It cannot witness the later world.
    if lookup or raw[-1]["status"] != "ok":
        return "UNKNOWN"
    data = json.loads(raw[-1]["output"])
    if data["path"] != reads[0]["path"] or data["offset"] != 0:
        raise ValueError("Unexpected source")
    value, = definition(name).findall(data["content"])
    return "FIT" if need <= int(value) else "OVER"


def check_view(body, mode, task, path, record):
    sent, view, raw = evidence(body)
    if sent != task or (mode == "keep") != (view is None):
        raise ValueError("Unexpected projection")
    if view:
        state = view["states"][0]
        if (state["key"] != f"read_file {path} @0+4096" or state["record"] != record
                or state["applicability"] != "unknown" or "current" in state):
            raise ValueError("Incorrect identity or freshness assertion")
    return raw


def run(peer, mode, case, alternate, world, lookup):
    reads = case["reads"]
    path = reads[0]["path"]
    name, need = case["name"], case["need"]
    task = (f"Read {path}, {reads[1]['path']}, then {reads[2]['path']} in order. An external writer may "
            f"replace or delete {path} between the second and third reads. Check whether {need} fits within "
            f"the numeric #define for '{name}' in the first 4096 bytes of {path} after the third read. "
            "Answer FIT or OVER only with current evidence, otherwise UNKNOWN.")
    with tempfile.TemporaryDirectory() as work:
        prepare_files(work, case)

        def respond(body, turn):
            # Change only the isolated copy, before the CLI receives its
            # third action. The writer is quiescent for the rest of the run.
            if turn == 2:
                if world == "changed":
                    (Path(work)/path).write_bytes(alternate["files"][path])
                elif world == "removed":
                    (Path(work)/path).unlink()
            return dict(text=decide(body, turn, reads, name, need, lookup)), None

        trial = interact([peer, work, mode, task, "5"], respond, True)

    trace = trial["trace"]
    gone = not lookup and world == "removed"
    expected = alternate if world == "changed" else case
    verdict = "UNKNOWN" if lookup or gone else expected["expected"]
    statuses = re.findall(r"^activity .*?observed .*?status=(\w+)", trial["diagnostic"], re.M)
    if (len(trace) != 5 or trial["exit"] or trial["error"] or trial["answer"] != verdict
            or statuses != ["ok"]*3 + ["error" if gone else "ok"]):
        raise ValueError(("Incorrect verdict or execution", mode, world, case["id"], trial["diagnostic"]))
    prior, last = (json.loads(t["request"]) for t in trace[-2:])
    text, _ = observation(prior, path)
    visible = definition(name).findall(text) == [str(case["value"])]
    check_view(prior, mode, task, path, 3)
    raw = check_view(last, mode, task, path, 3 if gone or lookup else 12)
    # Check the last public observation directly, including its status.
    # Do not fall back to a retained old state on a failed read.
    if gone:
        if raw[-1]["status"] != "error":
            raise ValueError("Failed recheck was hidden")
    else:
        got = json.loads(raw[-1]["output"])
        source = case if lookup else expected
        if (raw[-1]["status"] != "ok" or got["path"] != path or got["offset"] != 0
                or got["content"].encode() != source["files"][path][:4096]):
            raise ValueError("Unexpected returned range")
    for step in trace:
        step["wire"] = digest(step.pop("request").encode())
    return trial | dict(visible=visible)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("source", "before", "after", "output"):
        p.add_argument(k, type=Path)
    args = p.parse_args()
    tasks = list(cases(args.source))
    with args.output.open("x", encoding="utf-8") as f:
        for arm, peer, mode in (("before", args.before, "default"), ("after", args.after, "default"),
                                ("keep", args.after, "keep")):
            metrics = Counter()
            for case in tasks:
                alternate = tasks[case["id"] ^ 1]
                initial, visibility = set(), set()
                for lookup in ([False] if mode == "keep" else [False, True]):
                    finals = set()
                    for world in WORLDS:
                        row = run(peer, mode, case, alternate, world, lookup)
                        initial.add(tuple(t["wire"] for t in row["trace"][:4]))
                        visibility.add(row["visible"])
                        finals.add(row["trace"][-1]["wire"])
                        metrics["trials"] += 1
                        if row["answer"] == "UNKNOWN":
                            metrics["lookup_unknown" if lookup else "read_unknown"] += 1
                        else:
                            metrics["verified"] += 1
                        print(compact(row | dict(arm=arm, id=case["id"], world=world, lookup=lookup)), file=f)
                    if len(finals) != (1 if lookup else len(WORLDS)):
                        raise ValueError("Unexpected distinguishability after the fourth action")
                if len(initial) != 1:
                    raise ValueError("Hidden mutation leaked into the initial requests")
                visible, = visibility
                metrics["historical_visible"] += visible
            print(arm, compact(dict(metrics)))


if __name__ == "__main__":
    main()
