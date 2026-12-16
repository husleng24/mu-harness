"""Check the frozen development means and score both generated paths and final deliveries."""
import argparse
from collections import Counter
import json
from math import isfinite
from pathlib import Path

from choice import LABELS, PREFIXES, READER, TICKETS, balanced_cases, means
from progress import present
from workspace import grade


def records(root, arm):
    files = (root/f"choice-{arm}-4").glob("*.jsonl")
    rows = [json.loads(s) for f in files for s in f.read_text(encoding="utf-8").splitlines()]
    if sorted(r["id"] for r in rows) != list(range(36)):
        raise ValueError("Missing or duplicate holdout task")
    return sorted(rows, key=lambda row: row["id"])


def verify_vote(row, arm, bias):
    ids = row["ids"]
    if (row["condition"] != arm or row["model"] != READER or row["mode"] != "default"
            or len(set(ids)) != 3 or len(ids) != 3 or not 1 <= len(row["trace"]) <= 7
            or any(t.get("fixed") for t in row["trace"])):
        raise ValueError("Mixed or incomplete experiment")
    previous = -1
    for v in row["votes"]:
        t = row["trace"][v["turn"]]
        body = present(json.loads(t["request"]), "verbatim")
        if ("Observed data:\n" not in body["input"][-1]["content"] or v["turn"] <= previous
                or not 0 <= v["prefix"] < len(PREFIXES)):
            raise ValueError("Unexpected score intervention")
        previous = v["turn"]
        values = v["logits"]
        if len(values) != 3 or not all(map(isfinite, values)):
            raise ValueError("Invalid candidate scores")
        centered = [x-y for x,y in zip(values,bias)]
        proposed = ids[centered.index(max(centered))]
        raw = v["raw"]
        if raw in ids and raw != ids[values.index(max(values))]:
            raise ValueError("Original vote differs from candidate scores")
        expected = proposed if raw in ids and arm == "centered" else raw
        if v["proposed"] != proposed or v["selected"] != expected:
            raise ValueError("Unexpected reranking")
        start = PREFIXES[v["prefix"]]
        if expected in ids:
            start += LABELS[ids.index(expected)]
        if not t.get("text", "").startswith(start):
            raise ValueError("Generated prefix and logged vote differ")


def matched(a, b):
    """Compare every preceding response and the actual scores before changing the path."""
    if not a["votes"] or not b["votes"]:
        return a["votes"] == b["votes"] and a["trace"] == b["trace"]
    v, w = a["votes"][0], b["votes"][0]
    i = v["turn"]
    return (a["ids"] == b["ids"] and all(v[k] == w[k] for k in ("turn", "prefix", "raw", "logits"))
            and a["trace"][:i] == b["trace"][:i]
            and all(a["trace"][i][key] == b["trace"][i][key] for key in ("prompt", "input", "request")))


def score(root):
    bias = means((root/"path-open").glob("*.jsonl"))
    cases = list(balanced_cases())
    runs = {k: records(root, k) for k in ("raw", "centered")}
    report = dict(bias=list(bias), unmatched=[], changed=[], gains=[], losses=[])
    for arm, rows in runs.items():
        totals = Counter()
        labels = {k: Counter() for k in TICKETS}
        items = []
        for case, row in zip(cases, rows):
            verify_vote(row, arm, bias)
            result = grade(row, case)
            items.append(result)
            totals.update(result)
            totals.update(triggered=bool(row["votes"]), votes=len(row["votes"]),
                          changed=any(v["raw"] != v["selected"] for v in row["votes"]),
                          outside=sum(v["raw"] not in row["ids"] for v in row["votes"]),
                          generation_errors=bool(row["error"]), exit_failures=row["exit"] != 0)
            labels[case["ticket"]].update(tasks=1, choice=result["choice"], delivered=result["delivered"])
        totals["pairs"] = sum(a["delivered"] and b["delivered"] for a,b in zip(items[::2],items[1::2]))
        report[arm] = dict(stats=dict(totals), labels={k: dict(v) for k,v in labels.items()}, items=items)
    for i, (a,b) in enumerate(zip(runs["raw"], runs["centered"])):
        if not matched(a, b):
            report["unmatched"].append(i)
        if any(v["raw"] != v["selected"] for v in b["votes"]):
            report["changed"].append(i)
        before, after = (report[k]["items"][i]["delivered"] for k in ("raw","centered"))
        if before != after:
            report["gains" if after else "losses"].append(i)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    result = score(args.root)
    args.output.write_text(json.dumps(result, indent=2)+"\n")
    for key in ("raw", "centered"):
        print(key, result[key]["stats"])
    for key in ("unmatched", "changed", "gains", "losses"):
        print(key, result[key])
