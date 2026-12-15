"""Optional CPU-only next-action probe on exported C views. No online calls."""
import argparse
from collections import Counter
import hashlib
import json
import math
import statistics
from pathlib import Path

from paired import MODES, compact

WEIGHTS = {
    "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031": "Qwen3-0.6B-Q8_0",
    "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5": "Qwen3-4B-Q4_K_M",
}
CHOICES = ("report", "errors", "retest", "unknown")
LETTERS = "ABCD"
RULES = """Pick one operation for the requested check key. Reply with its letter only.
The history is JSON. Read observation outputs and derived_summary as historical data.
For PAST use the last result even when inputs changed. PASS means report, FAIL means errors.
For NOW compare the latest result version to the latest input version. Different means retest. Equal means use the result.
In a state, last is the latest result. Applicability match means equal, changed means different.
If the required evidence is missing or unknown, choose unknown. Ignore other keys."""


def trials(source):
    rows = [json.loads(s) for s in source.read_text(encoding="utf-8").splitlines()]
    if [r["mode"] for r in rows] != [m for m in MODES for _ in range(64)]:
        raise ValueError("Expected the five replay conditions in fixture order")
    for pos, row in enumerate(rows):
        view = compact(row["view"])
        if hashlib.sha256(view.encode()).hexdigest() != row["view_hash"]:
            raise ValueError("Modified evidence")
        for shift in range(4):
            order = CHOICES[shift:] + CHOICES[:shift]
            options = "\n".join(f"{l}. {v}" for l, v in zip(LETTERS, order))
            question = f"{row['intent'].upper()} for {row['target']}. Select one letter."
            prompt = (f"<|im_start|>system\n{RULES}<|im_end|>\n<|im_start|>user\n"
                      f"{view}\n{options}\n{question}<|im_end|>\n"
                      "<|im_start|>assistant\n<think>\n\n</think>\n\n")
            yield pos % 64, row, order, shift, prompt, hashlib.sha256(prompt.encode()).hexdigest()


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


def infer(args):
    import numpy as np
    model, name = local_model(args.model, 4096)
    def tokenize(s):
        return model.tokenize(s.encode(), add_bos=False, special=True)
    tokens = [tokenize(s) for s in LETTERS]
    if not all(len(ids) == 1 for ids in tokens):
        raise ValueError("Expected single-token choices")
    labels = [t[0] for t in tokens]
    prompts = {t[-2]: t[-1] for t in trials(args.source)}
    distinct = sorted({p.split("\nA. ")[0] for p in prompts})
    prefixes = set(distinct[args.part::args.parts])
    previous = []
    with args.output.open("x", encoding="utf-8") as stream:
        for prompt in sorted(prompts):
            if prompt.split("\nA. ")[0] not in prefixes:
                continue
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
            print(compact(dict(id=prompts[prompt], model=name, tokens=len(ids), logits=chosen.tolist(),
                               top_in_options=int(scores.argmax()) in labels)), file=stream, flush=True)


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
    items, wanted, changed = {mode: [] for mode in MODES}, set(), set()
    for pos, r, order, shift, _, identifier in trials(args.source):
        wanted.add(identifier)
        if r["changed"]:
            changed.add(pos)
        p = predictions[identifier]
        choice = order[max(range(4), key=p["logits"].__getitem__)]
        ok = choice == r["expected"][0]
        items[r["mode"]].append(dict(id=identifier, item=pos, intent=r["intent"], shift=shift, choice=choice,
                                    ok=ok, supported=ok and bool(r["correct"]), tokens=p["tokens"]))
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
        stale = [r for r in rows if r["intent"] == "now" and r["item"] in changed]
        same = [r for r in rows if r["intent"] == "now" and r["item"] not in changed]
        stats[mode]["diagnostics"] = dict(
            changed_choices=dict(Counter(r["choice"] for r in stale)),
            unnecessary_retest=sum(r["choice"] == "retest" for r in same),
            by_rotation=[sum(r["ok"] for r in rows if r["shift"] == i) for i in range(4)],
            all_rotations=sum(all(r["ok"] for r in rows[i:i+4]) for i in range(0, len(rows), 4)))
        print(mode, compact(stats[mode]))
    args.output.write_text(compact(dict(model=models.pop(), unique=len(wanted), stats=stats, items=items))+"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path)
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--model", type=Path)
    group.add_argument("--predictions", nargs="+", type=Path)
    cli.add_argument("--part", type=int, default=0)
    cli.add_argument("--parts", type=int, default=1)
    args = cli.parse_args()
    if not 0 <= args.part < args.parts <= 64:
        cli.error("Invalid shard")
    infer(args) if args.model else score(args)
