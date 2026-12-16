"""Measure optional path scores separately from actions and calibrate on development inputs."""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import combinations, product
import json
from pathlib import Path
import re

import acquire
from agent import render, reply
from choice import LABELS, PREFIXES, READER, means
from paired import compact
import progress
from reader import local_model, option_scorer
from sufficiency import possibilities
from workspace import evidence, check_visible, inputs

PREFIX = PREFIXES[0]
LAYOUTS = ("open", "transfer")


def requests(root, layout):
    """Yield the first turn where all inputs were read in order and the check is visible."""
    cases = list(progress.study(layout == "transfer"))
    files = (root/f"{layout}-focus-4").glob("*.jsonl")
    data = [json.loads(s) for p in files for s in p.read_text(encoding="utf-8").splitlines()]
    if sorted(r["id"] for r in data) != list(range(24)):
        raise ValueError("Incomplete source run")
    for r in sorted(data, key=lambda r: r["id"]):
        case = cases[r["id"]]
        progress.grade(r, case)
        seen = []
        status = re.findall(r"^activity .*?observed .*?status=(\w+)", r["diagnostic"], re.M)
        for i, t in enumerate(r["trace"]):
            body = json.loads(t["request"])
            _, snap, raw = evidence(body)
            shown = progress.present(body, "focus")
            if (seen == inputs(case) and status[:i] == ["ok"]*i and check_visible(snap, raw, case)
                    and "Observed data:\n" in shown["input"][-1]["content"]):
                yield r["id"], i, shown, t["prompt"]
                break
            if "text" not in t or (r["error"] and i+1 == len(r["trace"])):
                break
            actions = reply(t["text"], i+1)["response"]["output"]
            if len(actions) != 1:
                break
            if actions[0].get("name") == "read_file":
                seen.append(json.loads(actions[0]["arguments"]))
            elif actions[0].get("name") != "read_evidence":
                break


def probe(args):
    from jinja2.sandbox import ImmutableSandboxedEnvironment
    model, name = local_model(args.model, 8192)
    if name != READER:
        raise ValueError("Expected the 4B reader")
    template = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True).from_string(
        model.metadata["tokenizer.chat_template"])

    def ids(text):
        return model.tokenize(text.encode(), add_bos=False, special=True)

    with args.output.open("x", encoding="utf-8") as fp:
        for n, (i, turn, body, original) in enumerate(requests(args.root, args.layout)):
            if n % args.parts != args.part:
                continue
            text = render(template, body)
            if sha256(text.encode()).hexdigest() != original:
                raise ValueError("Input differs from the free run")
            question = text + PREFIX
            given = ids(question)
            for label, path in zip(LABELS, progress.TICKETS):
                candidate = ids(question+path+'"}}\n</tool_call>')
                if candidate[:len(given)+1] != given+ids(label) or len(ids(label)) != 1:
                    raise ValueError("Unexpected token boundary")
            model.reset()
            prediction = option_scorer(model, LABELS)(question)
            print(compact(dict(id=i, turn=turn, source=original, prompt=sha256(question.encode()).hexdigest(),
                               model=name, **prediction)), file=fp, flush=True)


def total_pairs(rows):
    counts = Counter()
    for x, y, a, b, px, py in rows:
        if a == b:
            raise ValueError("An effect needs opposite labels")
        # Subtracting a fixed bias vector from both x and y leaves this gap unchanged.
        gap = (x[a]-x[b]) - (y[a]-y[b])
        counts.update(total=1, both=int(px == a and py == b), changed=int(px != py),
                      forward=int(gap > 0), tie=int(gap == 0), backward=int(gap < 0))
    return dict(counts)


def analyze(root, layout, baseline=None):
    files = list((root/f"path-{layout}").glob("*.jsonl"))
    rows = [json.loads(s) for p in files for s in p.read_text(encoding="utf-8").splitlines()]
    allowed = {(i, turn, original) for i, turn, _, original in requests(root, layout)}
    if len(rows) != len(allowed) or {(r["id"], r["turn"], r["source"]) for r in rows} != allowed:
        raise ValueError("Missing or stale predictions")
    if not rows or any(r["model"] != READER or len(r["logits"]) != 3 for r in rows):
        raise ValueError("Bad score file")
    tasks = list(progress.study(layout == "transfer"))
    scores = {r["id"]: dict(zip(progress.TICKETS, r["logits"])) for r in rows}
    if (baseline is None) != (layout == "open"):
        raise ValueError("Only the development cohort sets the biases")
    bias = dict(zip(progress.TICKETS, means(files))) if baseline is None else baseline
    result = dict(bias=bias, eligible=len(rows), top=sum(r["top_in_options"] for r in rows))
    for mode in ("raw", "centered"):
        picks = {i: max(progress.TICKETS, key=lambda k: x[k]-(bias[k] if mode == "centered" else 0))
                 for i, x in scores.items()}
        gold = {i: tasks[i]["ticket"] for i in picks}
        pairs = total_pairs((scores[i], scores[i+1], gold[i], gold[i+1], picks[i], picks[i+1])
                            for i in range(0, 24, 2) if i in picks and i+1 in picks)
        result[mode] = dict(correct=sum(picks[i] == gold[i] for i in picks),
                            pairs=pairs, picks=[picks.get(i) for i in range(24)])
    return result


def sensitivity(root, size):
    _, scores = acquire.load_scores((root/("logits-"+size)).glob("*.jsonl"))
    groups = {}
    for flow, fields in acquire.FIELDS.items():
        results = []
        for shift in range(len(acquire.LETTERS)):
            rows = []
            for values in product(*fields.values()):
                order, _, key = acquire.prompt(flow, values, 0, shift)
                vector = {a: scores[key]["logits"][order.index(a)] for a in acquire.TICKETS}
                label, = possibilities(flow, values)
                rows.append((values, vector, label, max(vector, key=vector.get)))
            for (v, x, a, p), (w, y, b, q) in combinations(rows, 2):
                if a != b and sum(i != j for i, j in zip(v, w)) == 1:
                    results.append((x, y, a, b, p, q))
        groups[flow] = total_pairs(results)
    return groups


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--model", type=Path)
    cli.add_argument("--layout", choices=LAYOUTS)
    cli.add_argument("--part", type=int, default=0)
    cli.add_argument("--parts", type=int, default=1)
    args = cli.parse_args()
    if args.model:
        if not args.layout or not 0 <= args.part < args.parts <= 24:
            cli.error("Missing layout or invalid part")
        probe(args)
    else:
        dev = analyze(args.root, "open")
        report = dict(open=dev, transfer=analyze(args.root, "transfer", dev["bias"]),
                      finite={s: sensitivity(args.root, s) for s in ("06", "4")})
        args.output.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
