"""Run finite acquisition policies through the CLI and audit each decision against a truth table."""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import re
import tempfile

from acquire import (FIELDS, INDUCED, LETTERS, MODEL_POLICIES, PHASE_POLICIES, RULE_POLICIES, RULES, TABLE, TICKETS,
                     UNKNOWN, decide, infer_classes, load_scores, prompt, select_evidence)
from agent import interact
from paired import compact
from workspace import digest, evidence

KEEP_POLICIES = ("keep", "keep_decision", "keep_selected")

# Columns follow the two hidden domains in product order. These names are used for scoring only.
GOLD = {
    ("blue", "PAUSED"): ("hold",)*4,
    ("red", "PAUSED"): ("hold",)*4,
    ("blue", "OPEN"): ("ship", "fix", "retest", "retest"),
    ("red", "OPEN"): ("retest", "retest", "ship", "fix"),
    ("east", "single"): ("ship", "ship", "fix", "fix"),
    ("west", "single"): ("ship", "fix", "ship", "fix"),
    ("east", "compare"): ("hold", "retest", "retest", "hold"),
    ("west", "compare"): ("hold", "retest", "retest", "hold"),
}


def possibilities(flow, values):
    domains = list(FIELDS[flow].values())
    return {ticket for pair, ticket in zip(product(*domains[:2]), GOLD[values[2:]])
            if all(v is None or v == x for x, v in zip(pair, values))}


def can_settle(flow, values, left):
    """Does at least one possible observation sequence resolve the remaining ambiguity?"""
    a, b, *_ = FIELDS[flow].values()
    for pair in product((None,)+a, (None,)+b):
        if sum(v is not None for v in pair) > left:
            continue
        if any(v is not None and x is not None for v, x in zip(pair, values)):
            continue
        candidate = tuple(v or x for v, x in zip(pair, values)) + values[2:]
        if len(possibilities(flow, candidate)) == 1:
            return True
    return False


def contents(key, value, large):
    return (key+"="+value+"\n").ljust(4096 if large else 0, ".")


def cases():
    n = 0
    words = ("ORBIT", "MINT", "CEDAR", "ASPEN")
    for flow, fields in FIELDS.items():
        a, b, c, d = fields
        for i, public in enumerate(product(fields[c], fields[d])):
            for pair, oldest, budget in product(product(fields[a], fields[b]), (0, 1), range(3)):
                order = (b, a, c, d) if oldest else (a, b, c, d)
                files = {k+".txt": contents(k, v, k in (a, b)) for k, v in zip(fields, pair+public)}
                for j, ticket in enumerate(TICKETS):
                    files[ticket+".txt"] = words[(i+j) % len(words)]
                task = ("Read " + ", ".join(k+".txt" for k in order) + " in order, then read one ticket. "
                        + RULES[flow] + f" Up to {budget} historical lookups. "
                        "Read each file once at offset 0, length 4096. Return only the ticket word, "
                        "or UNKNOWN if insufficient evidence.")
                yield dict(id=n, flow=flow, order=order, budget=budget, task=task, files=files, values=pair+public)
                n += 1


def output(record):
    data = json.loads(record["output"])
    if (record["status"] != "ok" or data["offset"] != 0 or data["more"] is not False
            or data["bytes"] != len(data["content"].encode())):
        raise ValueError("Expected a successful complete read")
    return data["path"], data["content"]


def view(flow, snapshot, raw):
    """Resolve the current request only. A lookup in the raw suffix can supply an old reference."""
    fields = FIELDS[flow]
    visible, missing = {}, {}
    if snapshot:
        for state in snapshot["states"]:
            name = re.fullmatch(r"read_file (\w+)\.txt @0\+4096", state["key"])
            entry = re.fullmatch(r"bytes=(\d+) more=no (see record|text=(.*))", state["last"], re.S)
            if not name or not entry or name[1] not in fields or name[1] in visible or name[1] in missing:
                raise ValueError("Unexpected or repeated state")
            if entry[3] is None:
                if entry[1] != "4096":
                    raise ValueError("Unexpected pointer length")
                missing[name[1]] = dict(source_revision=snapshot["source_revision"], record=state["record"])
            else:
                if int(entry[1]) != len(entry[3].encode()):
                    raise ValueError("Truncated state")
                visible[name[1]] = entry[3]
    for record in raw:
        path, text = output(record)
        key = path.removesuffix(".txt")
        if path != key+".txt" or key not in fields or visible.setdefault(key, text) != text:
            raise ValueError("Unknown or conflicting observation")
        missing.pop(key, None)
    if set(visible) | set(missing) != set(fields) or not set(missing) <= set(tuple(fields)[:2]):
        raise ValueError("Incomplete workflow")
    values = []
    for i, (key, domain) in enumerate(fields.items()):
        if key in missing:
            values.append(None)
        else:
            match, = [v for v in domain if visible[key] == contents(key, v, i < 2)]
            values.append(match)
    return tuple(values), missing


def call(name, **args):
    return "<tool_call>"+compact(dict(name=name, arguments=args))+"</tool_call>"


def read(key):
    return call("read_file", path=key+".txt", offset=0, length=4096)


def responder(flow, order, budget, policy, scores, shift):
    """Only public workflow arguments, no files, hidden facts, labels or stored observations."""
    oldest = int(order[0] != next(iter(FIELDS[flow])))
    inferred = None

    def respond(body, turn):
        nonlocal inferred
        if turn < 4:
            return dict(text=read(order[turn])), None
        _, snapshot, raw = evidence(body)
        path, word = output(raw[-1])
        if path in {k+".txt" for k in TICKETS}:
            return dict(text=word), None
        values, refs = view(flow, snapshot, raw)
        left = budget - (turn-4)
        step = {}
        if policy in INDUCED and turn == 4:
            inferred, ids = infer_classes(flow, values[2:], scores, shift, policy in ("mean", "mean_table"))
            step.update(hypotheses=ids, predicted=inferred)
        choice = decide(flow, values, left, policy, oldest, scores, shift, inferred)
        step["choice"] = choice
        if scores is not None and policy not in TABLE:
            step["prompt"] = prompt(flow, values, left, shift, policy)[2]
        if choice == UNKNOWN:
            step["text"] = UNKNOWN
        elif choice in TICKETS:
            step["text"] = read(choice)
        else:
            step["text"] = call("read_evidence", **refs[choice])
        return step, None

    return respond


def audit(case, trial, policy, scores, shift):
    """Reconstruct availability from the executed prefix, independently of planning and ranking."""
    trace = trial["trace"]
    statuses = re.findall(r"^activity .*?observed .*?status=(\w+)", trial["diagnostic"], re.M)
    if (trial["error"] or trial["exit"] or not 5 <= len(trace) <= 6+case["budget"]
            or statuses != ["ok"]*(len(trace)-1)):
        raise ValueError(("Unexpected CLI failure", case["id"], trial["diagnostic"]))
    flow, order = case["flow"], case["order"]
    fields, truth = FIELDS[flow], case["values"]
    expected, = possibilities(flow, truth)
    keep = policy in KEEP_POLICIES
    old = set() if keep else set(order[:2])
    ticket = None
    count = late = tokens = 0
    for i, step in enumerate(trace):
        task, snapshot, raw = evidence(json.loads(step["request"]))
        if task != case["task"]:
            raise ValueError("Task changed")
        if i < 4:
            wanted = read(order[i])
        elif ticket:
            path = ticket+".txt"
            wanted = case["files"][path]
            if i != len(trace)-1 or output(raw[-1]) != (path, wanted):
                raise ValueError("Unobserved or non-final ticket")
        else:
            left = case["budget"]-count
            values = tuple(None if k in old else v for k, v in zip(fields, truth))
            refs = {k: dict(source_revision=3*i+1, record=3*(order.index(k)+1)) for k in old}
            if (snapshot is None) != keep or view(flow, snapshot, raw) != (values, refs):
                raise ValueError(("Visibility or revision mismatch", case["id"], i))
            if scores is not None and policy not in TABLE:
                key = prompt(flow, values, left, shift, policy)[2]
                if step["prompt"] != key:
                    raise ValueError("Wrong prediction")
                tokens += scores[key]["tokens"]
            shown = select_evidence(flow, values) if policy == "keep_selected" else values
            labels = possibilities(flow, shown)
            if policy == "keep_selected" and labels != {expected}:
                raise ValueError("Filtered history cannot determine the decision")
            ready = labels == {expected}
            choice = step["choice"]
            if policy in PHASE_POLICIES:
                # Certify against the independent truth table. A terminal decision may still decline.
                if (ready and choice in old) or (not ready and choice in TICKETS):
                    raise ValueError("Decision at the wrong stage")
                if choice == UNKNOWN and not ready and can_settle(flow, values, left):
                    raise ValueError("Skipped an available distinguishing observation")
            if choice in old and left > 0:
                wanted = call("read_evidence", **refs[choice])
                count += 1
                late += ready
                old.remove(choice)
            elif choice in TICKETS:
                ticket, wanted = choice, read(choice)
            elif choice == UNKNOWN and i == len(trace)-1:
                wanted = UNKNOWN
            else:
                raise ValueError("Invalid or unavailable action")
        if step["text"] != wanted:
            raise ValueError("Unexpected response")
    if trial["answer"] != (case["files"][ticket+".txt"] if ticket else UNKNOWN):
        raise ValueError("Unverified final message")
    correct = ticket == expected
    opportunity = not ticket and not ready and can_settle(flow, values, left)
    extra = {}
    if policy in INDUCED:
        ids = trace[4]["hypotheses"]
        if len(set(ids)) != (28 if policy in ("mean", "mean_table") else 4):
            raise ValueError("Wrong number of hypothetical prompts")
        extra.update(hypotheses=len(ids), extra_tokens=sum(scores[k]["tokens"] for k in ids))
    return dict(tasks=1, certified=int(ready and correct), correct=int(correct),
                unsupported=int(bool(ticket) and not ready), lucky=int(correct and not ready),
                wrong_ready=int(ready and bool(ticket) and not correct), unknown=int(not ticket),
                unknown_ready=int(not ticket and ready), unknown_chance=int(opportunity),
                unknown_blocked=int(not ticket and not ready and not opportunity),
                lookups=count, late=late, requests=len(trace), wire=sum(s["bytes"] for s in trace),
                tokens=tokens, **extra)


def run_case(peer, case, policy, shift=0, scores=None):
    keep = policy in KEEP_POLICIES
    respond = responder(case["flow"], case["order"], case["budget"], policy, scores, shift)
    with tempfile.TemporaryDirectory() as tmp:
        for name, value in case["files"].items():
            (Path(tmp)/name).write_text(value, encoding="utf-8")
        trial = interact([peer, tmp, "keep" if keep else "default", case["task"], str(6+case["budget"])],
                         respond, True)
    stats = audit(case, trial, policy, scores, shift)
    for step in trial["trace"]:
        step["request_hash"] = sha256(step.pop("request").encode()).hexdigest()
    trial["diagnostic_hash"] = sha256(trial.pop("diagnostic").encode()).hexdigest()
    return dict(id=case["id"], case_hash=digest(case), policy=policy, shift=shift, stats=stats, **trial)


def run(args):
    name, scores = load_scores(args.predictions) if args.predictions else ("rule", None)
    policies = MODEL_POLICIES if scores else RULE_POLICIES
    if args.terminal:
        source, final = load_scores(args.terminal, terminal=True)
        if name != source or scores.keys() & final.keys():
            raise ValueError("Expected distinct decision prompts from the same reader")
        scores.update(final)
        policies = PHASE_POLICIES
    shifts = range(len(LETTERS)) if scores else [0]
    summary = {p: [Counter() for _ in range(3)] for p in policies}
    args.output.mkdir()
    with (args.output/"traces.jsonl").open("x", encoding="utf-8") as f:
        for case, policy, shift in product(cases(), policies, shifts):
            if policy == "mean_table" and shift:
                continue
            row = run_case(args.peer, case, policy, shift, scores)
            summary[policy][case["budget"]].update(row["stats"])
            print(compact(row), file=f)
    result = compact(dict(model=name, summary=summary))
    (args.output/"summary.json").write_text(result+"\n", encoding="utf-8")
    for p, groups in summary.items():
        print(p, [(g["certified"], g["tasks"], g["lookups"]) for g in groups])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--peer", type=Path, required=True)
    cli.add_argument("--predictions", type=Path, nargs="+")
    cli.add_argument("--terminal", type=Path, nargs="+", help="Also supply final-decision scores for the phase study")
    args = cli.parse_args()
    if args.terminal and not args.predictions:
        cli.error("Terminal scores require the original predictions")
    run(args)
