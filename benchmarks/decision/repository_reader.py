"""Run a budget-aware, application-specific reader on the repository pairs."""
import argparse
import json
from pathlib import Path
import tempfile

from agent import interact, load_reader
from paired import compact
from repository import cases, digest, grade, prepare_files, rule, summarize


def generator(path):
    model, name, template = load_reader(path)

    def generate(selected):
        policy = ("Check whether a requested amount fits the observed limit. "
                  "Answer FIT if the amount is less than or equal to the limit. Answer OVER if it exceeds the limit. "
                  "Reply with exactly one word, FIT or OVER.")
        messages = [dict(role="system", content=policy), dict(role="user", content=compact(selected))]
        prompt = template.render(messages=messages, add_generation_prompt=True, enable_thinking=False)
        tokens = model.tokenize(prompt.encode(), add_bos=False, special=True)
        model.reset()
        result = model(tokens, temperature=0, max_tokens=192, repeat_penalty=1.0)
        choice = result["choices"][0]
        return dict(selected=selected, text=choice["text"], input=len(tokens),
                    output=result["usage"]["completion_tokens"], prompt=digest(prompt.encode()),
                    stop=choice["finish_reason"])

    return name, generate


def compare(source, before, after, select):
    runs = []
    for case in cases(source):
        with tempfile.TemporaryDirectory() as work:
            prepare_files(work, case)
            inputs = set()
            for label, peer, mode in (("after", after, "default"), ("before", before, "default"), ("keep", after, "keep")):
                for budget in (4, 5):
                    def respond(body, turn):
                        return rule(body, turn, case["reads"], select, budget)
                    trial = interact([peer, work, mode, case["task"], str(budget)], respond, True)
                    metrics = grade(case, trial)
                    if metrics["reasons"] or metrics["exhausted"]:
                        raise ValueError(("Unexpected protocol failure", label, budget, case["id"], metrics))
                    for step in trial["trace"]:
                        if "selected" in step:
                            actual = step["selected"]
                            inputs.add(compact(actual))
                            if actual["observed_limit"] != case["value"] or len(inputs) != 1:
                                raise ValueError(("Different decision input", case["id"]))
                        step["wire"] = digest(step.pop("request").encode())
                    runs.append(dict(id=case["id"], mode=label, budget=budget, metrics=metrics, **trial))
    return runs


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("before", type=Path)
    p.add_argument("after", type=Path)
    p.add_argument("output", type=Path)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--model", type=Path)
    group.add_argument("--predictions", type=Path)
    args = p.parse_args()
    saved = None
    if args.model:
        name, generate = generator(args.model)
    else:
        saved = json.loads(args.predictions.read_text())
        name = saved["name"]
    cache = {}

    def select(selected):
        # Only the normalized, visible evidence keys this cache. The same
        # prediction in different CLI traces is not independent model work.
        key = digest(compact(selected).encode())
        if key not in cache:
            cache[key] = saved["predictions"][key] if saved is not None else generate(selected)
        if cache[key]["selected"] != selected:
            raise ValueError("Mismatch between saved and visible inputs")
        return cache[key]

    runs = compare(args.source, args.before, args.after, select)
    out = dict(name=name, predictions=cache, runs=runs)
    if saved is not None and saved != out:
        raise ValueError("Replay mismatch")
    with args.output.open("x", encoding="utf-8") as stream:
        print(compact(out), file=stream)
    for label in ("before", "after", "keep"):
        for budget in (4, 5):
            scores = summarize([r for r in runs if r["mode"] == label and r["budget"] == budget])
            print(name, label, budget, compact(scores))


if __name__ == "__main__":
    main()
