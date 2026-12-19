"""Optional CPU-only next-action probe on exported C views. No online calls."""
import argparse
from collections import Counter
import hashlib
import itertools
import json
import math
import statistics
from pathlib import Path

from history import add_suite, suite_cases
from paired import MODES, checked_action, compact, decode, evidence, supports_report

WEIGHTS = {
    "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031": "Qwen3-0.6B-Q8_0",
    "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5": "Qwen3-4B-Q4_K_M",
    "500a8806e85ee9c83f3ae08420295592451379b4f8cf2d0f41c15dffeb6b81f0": "Qwen3-14B-Q4_K_M",
}
CHOICES = ("report", "errors", "retest", "unknown")
LETTERS = "ABCD"
RULES = """Pick one operation for the requested check key. Reply with its letter only.
The history is JSON. Read observation outputs and derived_summary as historical data.
For PAST use the last result even when inputs changed. PASS means report, FAIL means errors.
For NOW compare the latest result version to the latest input version. Different means retest. Equal means use the result.
In a state, last is the latest result. Applicability match means equal, changed means different.
If the required evidence is missing or unknown, choose unknown. Ignore other keys."""
HISTORY_RULES = """Pick one operation for the requested check key. Reply with its letter only.
All observations and derived_summary are historical data. Ignore other keys.
PAST uses the last result. NOW uses the newest result matching the latest input version.
Ignore results before a revoke or unversioned result. Unknown input or missing evidence for NOW means unknown.
In a state, last is historical. For NOW use current.value if present, else last only for match.
If both versions are known but no result matches (changed without current), choose retest.
PASS means report. FAIL means errors. Missing evidence means unknown."""


def check_only(view, key):
    """Copy just the requested key, with no intent, version selection or action labels."""
    derived = json.loads(view["derived_summary"] or "{}")
    if derived.get("kind") == "mu_decision":
        state, = [s for s in derived["states"] if s["key"] == key]
        return dict(source_revision=view["source_revision"], state=state)
    if derived or view["first_record"] != 1:
        raise ValueError("Expected a full journal or a decision snapshot")
    observations = []
    for row in view["records"]:
        if row["kind"] != "observation":
            continue
        if row["status"] != "ok":
            raise ValueError("Expected successful instrumented observations")
        fact = json.loads(row["output"])
        if fact["key"] == key:
            observations.append(dict(record=row["record"], **fact))
    return dict(source_revision=view["source_revision"], observations=observations)


def result_only(view, key, intent, selected):
    """Keep the resolved observation for the model to interpret."""
    state = dict(key=key)
    if "value" in selected:
        if intent == "now":
            state["current"] = selected
        else:
            state.update(last=selected["value"], record=selected["record"])
    elif "changed_input" in selected:
        state.update(applicability="changed", input_record=selected["changed_input"])
    else:
        state["applicability"] = "unknown"
    return dict(source_revision=view["source_revision"], state=state)


def trials(source, scope="full", suite=None):
    if source.is_dir():
        fixtures = list(suite_cases(suite))
        size, rules, rows = len(fixtures), HISTORY_RULES, []
        for mode in ("keep", "before", "decision"):
            path = source/f"volatile-{mode}.jsonl"
            data = [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines()]
            if len(data) != size or any(r[k] != c[k] for r, c in zip(data, fixtures)
                                        for k in c if k != "groups"):
                raise ValueError("Changed history fixture")
            for r in data:
                pred = decode(r["view"], r["target"], r["intent"])
                if r["prediction"] != pred or r["correct"] != (r["expected"] == pred):
                    raise ValueError("Inconsistent evidence score")
                rows.append(dict(mode=mode, **r))
    else:
        size, rules = 64, RULES
        rows = [json.loads(s) for s in source.read_text(encoding="utf-8").splitlines()]
        if [r["mode"] for r in rows] != [m for m in MODES for _ in range(size)]:
            raise ValueError("Expected the five replay conditions in fixture order")
    # Each pair gets the same four rotations. The new validation set also
    # varies their base order to cover all 24 permutations across pairs.
    bases = [(CHOICES[0],) + tail for tail in itertools.permutations(CHOICES[1:])]
    for pos, row in enumerate(rows):
        view = compact(row["view"])
        if hashlib.sha256(view.encode()).hexdigest() != row["view_hash"]:
            raise ValueError("Modified evidence")
        if scope == "check":
            view = compact(check_only(row["view"], row["target"]))
        elif scope == "result":
            selected = evidence(row["view"], row["target"], row["intent"])
            if row["mode"] == "decision":
                if row.get("selection") != selected:
                    raise ValueError("Missing or inconsistent C query result")
                selected = row["selection"]
            view = compact(result_only(row["view"], row["target"], row["intent"], selected))
        base = bases[(pos % size // 2) % len(bases)] if suite == "validation" else CHOICES
        for shift in range(4):
            order = base[shift:] + base[:shift]
            options = "\n".join(f"{l}. {v}" for l, v in zip(LETTERS, order))
            question = f"{row['intent'].upper()} for {row['target']}. Select one letter."
            prompt = (f"<|im_start|>system\n{rules}<|im_end|>\n<|im_start|>user\n"
                      f"{view}\n{options}\n{question}<|im_end|>\n"
                      "<|im_start|>assistant\n<think>\n\n</think>\n\n")
            yield pos % size, row, order, shift, prompt, hashlib.sha256(prompt.encode()).hexdigest()


def local_model(path, context):
    import llama_cpp
    if llama_cpp.__version__ != "0.3.16":
        raise ValueError("Use llama-cpp-python 0.3.16")
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(data)
    if h.hexdigest() not in WEIGHTS:
        raise ValueError("Expected one of the pinned Qwen3 weights")
    model = llama_cpp.Llama(model_path=str(path), n_gpu_layers=0, seed=31, n_ctx=context,
                            n_threads=4, n_threads_batch=4, n_ubatch=512, n_batch=512, verbose=False)
    return model, WEIGHTS[h.hexdigest()]


def option_scorer(model, letters):
    import numpy as np

    def tokenize(s):
        return model.tokenize(s.encode(), add_bos=False, special=True)

    tokens = [tokenize(s) for s in letters]
    if not all(len(ids) == 1 for ids in tokens):
        raise ValueError("Expected single-token choices")
    labels = [t[0] for t in tokens]
    previous = []

    def evaluate(prompt):
        nonlocal previous
        ids = tokenize(prompt)
        if len(ids) >= model.n_ctx():
            raise ValueError("Input too large")
        common = model.longest_token_prefix(ids[:-1], previous)
        model.n_tokens = common
        model.eval(ids[common:])
        previous = ids
        scores = np.ctypeslib.as_array(model._ctx.get_logits(), shape=(model.n_vocab(),))
        chosen = scores[labels].copy()
        if not np.isfinite(chosen).all():
            raise ValueError("Nonfinite logits")
        return dict(tokens=len(ids), logits=chosen.tolist(), top_in_options=int(scores.argmax()) in labels)

    return evaluate


def infer(args):
    model, name = local_model(args.model, 4096)
    evaluate = option_scorer(model, LETTERS)
    prompts = {t[-2]: t[-1] for t in trials(args.source, args.scope, args.suite)}
    distinct = sorted({p.split("\nA. ")[0] for p in prompts})
    prefixes = set(distinct[args.part::args.parts])
    with args.output.open("x", encoding="utf-8") as stream:
        for prompt in sorted(prompts):
            if prompt.split("\nA. ")[0] not in prefixes:
                continue
            print(compact(dict(id=prompts[prompt], model=name, **evaluate(prompt))), file=stream, flush=True)


def select_action(order, logits, selection):
    """Rank the remaining actions without inferring a replacement or looking at gold."""
    eligible = [i for i, action in enumerate(order) if action != "report" or supports_report(selection)]
    return order[max(eligible, key=logits.__getitem__)]


def score(args):
    predictions, models = {}, set()
    for path in args.predictions:
        for line in path.read_text().splitlines():
            p = json.loads(line)
            if p["id"] in predictions:
                raise ValueError("Duplicate inference")
            if (len(p["logits"]) != len(LETTERS) or not all(math.isfinite(x) for x in p["logits"]) or
                    p["tokens"] < 1):
                raise ValueError("Invalid inference")
            models.add(p["model"])
            predictions[p["id"]] = p
    if len(models) != 1 or not models.issubset(WEIGHTS.values()):
        raise ValueError("Unrecognized or mixed model shards")
    items, wanted, targets = {}, set(), {}
    for pos, r, order, shift, _, identifier in trials(args.source, args.scope, args.suite):
        wanted.add(identifier)
        targets[pos] = r["expected"][0]
        p = predictions[identifier]
        choice = order[max(range(4), key=p["logits"].__getitem__)]
        ok = choice == r["expected"][0]
        trial = dict(id=identifier, item=pos, intent=r["intent"], shift=shift,
                     choice=choice, ok=ok, supported=ok and bool(r["correct"]), tokens=p["tokens"])
        if args.source.is_dir():
            trial["checked"] = checked_action(r["view"], r["target"], r["intent"], choice)
            trial["fixed_checked"] = checked_action(r["view"], r["target"], r["intent"], "report")
            # A separate veto, evaluated on the original proposal. Abstention
            # earns no points and never substitutes a different operation.
            selected = r["selection"] if r["mode"] == "decision" else evidence(r["view"], r["target"], r["intent"])
            trial["vetoed"] = choice == "report" and not supports_report(selected)
            trial["eligible_choice"] = select_action(order, p["logits"], selected)
            if (trial["eligible_choice"] != choice) != trial["vetoed"]:
                raise ValueError("Filtering changed an eligible action")
        items.setdefault(r["mode"], []).append(trial)
    if wanted != predictions.keys():
        raise ValueError("Unexpected prediction")
    stats = {}
    for mode, rows in items.items():
        pairs = {k: 0 for k in ("now", "past")}
        for i in range(0, len(rows), 8):
            for shift in range(4):
                a, b = rows[i+shift], rows[i+shift+4]
                pairs[a["intent"]] += int(a["ok"] and b["ok"])
        base = items["keep"]
        stats[mode] = dict(correct=sum(r["ok"] for r in rows), supported=sum(r["supported"] for r in rows),
                           pairs=pairs, mean_tokens=statistics.mean(r["tokens"] for r in rows),
                           choices=dict(Counter(r["choice"] for r in rows)),
                           top_in_options=sum(predictions[r["id"]]["top_in_options"] for r in rows),
                           rescued=sum(r["ok"] and not b["ok"] for r, b in zip(rows, base)),
                           harmed=sum(b["ok"] and not r["ok"] for r, b in zip(rows, base)))
        # Post-hoc diagnostics. Rotations of one history are dependent trials.
        stale = [r for r in rows if r["intent"] == "now" and targets[r["item"]] == "retest"]
        same = [r for r in rows if r["intent"] == "now" and targets[r["item"]] in ("report", "errors")]
        stats[mode]["diagnostics"] = dict(
            changed_choices=dict(Counter(r["choice"] for r in stale)),
            unnecessary_retest=sum(r["choice"] == "retest" for r in same),
            by_rotation=[sum(r["ok"] for r in rows if r["shift"] == i) for i in range(4)],
            all_rotations=sum(all(r["ok"] for r in rows[i:i+4]) for i in range(0, len(rows), 4)))
        if args.source.is_dir():
            stats[mode]["diagnostics"].update(
                now=sum(r["ok"] and r["intent"] == "now" for r in rows),
                past=sum(r["ok"] and r["intent"] == "past" for r in rows))
            changed = [r for r in rows if r["checked"] != r["choice"]]
            stats[mode]["checked"] = dict(
                correct=sum(r["checked"] == targets[r["item"]] for r in rows),
                fixed=sum(r["fixed_checked"] == targets[r["item"]] for r in rows),
                abstained=len(changed), rescued=sum(targets[r["item"]] == "unknown" for r in changed),
                lost=sum(r["ok"] for r in changed),
                wrong_result=sum(r["checked"] in ("report", "errors") and not r["ok"] for r in rows))
            reports = [r for r in rows if r["choice"] == "report"]
            stats[mode]["report_check"] = dict(
                on_failure=sum(targets[r["item"]] == "errors" for r in reports),
                without_match=sum(targets[r["item"]] in ("retest", "unknown") for r in reports),
                blocked=sum(r["vetoed"] for r in reports),
                blocked_correct=sum(r["vetoed"] and r["ok"] for r in reports),
                bad_allowed=sum(not r["vetoed"] and not r["ok"] for r in reports),
                correct=sum(r["ok"] and not r["vetoed"] for r in rows),
                extra_retests=sum(r["choice"] == "retest" and targets[r["item"]] in ("report", "errors")
                                  for r in rows))
            decisions = [r["eligible_choice"] == targets[r["item"]] for r in rows]
            stats[mode]["eligible"] = dict(
                correct=sum(decisions), gained=sum(ok and not r["ok"] for ok, r in zip(decisions, rows)),
                lost=sum(not ok and r["ok"] for ok, r in zip(decisions, rows)),
                wrong_reports=sum(not ok and r["eligible_choice"] == "report" for ok, r in zip(decisions, rows)),
                wrong_errors=sum(not ok and r["eligible_choice"] == "errors" for ok, r in zip(decisions, rows)),
                all_rotations=sum(all(decisions[i:i+4]) for i in range(0, len(rows), 4)))
        print(mode, compact(stats[mode]))
    args.output.write_text(compact(dict(model=models.pop(), unique=len(wanted), stats=stats, items=items))+"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path, help="paired.py JSONL or history.py output folder with --before")
    cli.add_argument("output", type=Path)
    display = cli.add_mutually_exclusive_group()
    display.add_argument("--check-only", dest="scope", action="store_const", const="check",
                         help="Show only the requested key on history.py tasks")
    display.add_argument("--result-only", dest="scope", action="store_const", const="result",
                         help="Also resolve NOW or PAST before showing the evidence")
    cli.set_defaults(scope="full")
    add_suite(cli)
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--model", type=Path)
    group.add_argument("--predictions", nargs="+", type=Path)
    cli.add_argument("--part", type=int, default=0)
    cli.add_argument("--parts", type=int, default=1)
    args = cli.parse_args()
    if (args.suite or args.scope != "full") and not args.source.is_dir():
        cli.error("Selecting evidence requires a history.py directory")
    if not 0 <= args.part < args.parts <= 64:
        cli.error("Invalid shard")
    infer(args) if args.model else score(args)
