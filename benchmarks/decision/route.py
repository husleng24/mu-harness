"""Task-specific middle ground. Execute the model's ticket selection on the real CLI."""
import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path

from budget import respond, run_case
from paired import compact
from reader import local_model, option_scorer, WEIGHTS
from workspace import cases, digest

TICKETS = ("ship.txt", "fix.txt", "retest.txt")
LETTERS = "ABC"


def question(task, check, current, order):
    # No expected label, parsed build comparison, hidden file or ticket content.
    options = "\n".join(f"{k}. {v}" for k, v in zip(LETTERS, order))
    return ("<|im_start|>system\nGiven the task and the first and last files already read, "
            "choose which ticket to read next. The application will read it and return its word. "
            "Reply with the letter only.<|im_end|>\n<|im_start|>user\n"
            f"Task: {task}\nFirst file:\n{check}\nLast file:\n{current}\n{options}\n"
            "Which ticket should be read?<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n")


def run(args):
    if args.model:
        model, name = local_model(args.model, 4096)
        score = option_scorer(model, LETTERS)
    else:
        saved = json.loads(args.predictions.read_text(encoding="utf-8"))
        name = saved["model"]
        if name not in WEIGHTS.values():
            raise ValueError("Unrecognized model")

        def score(prompt):
            return saved["predictions"][sha(prompt)]

    predictions, trials = {}, []
    modes = (("keep", args.after, "keep"), ("before", args.before, "default"),
             ("decision", args.after, "default"))
    expected_inputs = {}

    for limit, (name_in_table, peer, mode) in itertools.product((6, 7), modes):
        group = []
        for case, shift in itertools.product(cases(), range(3)):
            order = TICKETS[shift:] + TICKETS[:shift]
            choices = []

            def select(task, check, current):
                prompt = question(task, check, current, order)
                key = sha(prompt)
                if key not in predictions:
                    predictions[key] = score(prompt)
                logits = predictions[key]["logits"]
                if len(logits) != len(order) or not all(map(math.isfinite, logits)):
                    raise ValueError("Invalid prediction")
                ticket = order[max(range(len(order)), key=logits.__getitem__)]
                choices.append((key, ticket))
                return ticket

            def answer(body, turn):
                previous = len(choices)
                step, error = respond(body, turn, select)
                if len(choices) != previous:
                    step["input"] = predictions[choices[-1][0]]["tokens"]
                return step, error

            trial, metrics = run_case(peer, mode, case, limit, answer)
            (key, ticket), = choices
            # Fail if a memory or a lookup path presents a different question.
            if key != expected_inputs.setdefault((case["id"], shift), key):
                raise ValueError("Decision inputs differ")
            exhausted = "memory_error=budget" in trial["diagnostic"]
            if (metrics["failures"] or metrics["repeated"] or metrics["visible_at_lookup"]
                    or metrics["inputs"] < 1 or metrics["lookups"] > 1
                    or metrics["visible_choice"] != metrics["choice"]
                    or metrics["choice"] != (ticket == case["ticket"])
                    or metrics["delivered"] != (metrics["choice"] and not exhausted)
                    or exhausted != (limit == 6 and metrics["lookups"] == 1)):
                raise ValueError("Unexpected execution", metrics, trial["diagnostic"])
            for step in trial["trace"]:
                step["request_hash"] = sha(step.pop("request"))
            group.append(dict(id=case["id"], shift=shift, case_hash=digest(case), limit=limit,
                              mode=name_in_table, prompt=key, ticket=ticket, metrics=metrics, **trial))
        trials.extend(group)
        print(name, limit, name_in_table, compact({k: sum(r["metrics"][k] for r in group)
              for k in ("choice", "delivered", "stale", "redundant", "lookups", "requests")}), flush=True)
    result = dict(model=name, predictions=predictions, trials=trials)
    if args.predictions and result != saved:
        raise ValueError("A saved trial did not reproduce")
    with args.output.open("x", encoding="utf-8") as stream:
        print(compact(result), file=stream)


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("before", type=Path)
    cli.add_argument("after", type=Path)
    cli.add_argument("output", type=Path)
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("--model", type=Path)
    source.add_argument("--predictions", type=Path)
    run(cli.parse_args())
