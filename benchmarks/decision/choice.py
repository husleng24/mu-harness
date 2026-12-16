"""A held-out test of a first-token intervention in otherwise free tool generation."""
import argparse
import json
from math import isfinite
from pathlib import Path
from statistics import mean
import tempfile

from agent import execute
from paired import compact
from progress import TICKETS, present
from reader import local_model
from workspace import CHAIN, NOW, PAST, TASK, digest, grade

LABELS = ("ship", "fix", "re")
PREFIXES = tuple('<tool_call>\n{"name": "read_file", "arguments": {'+start+'"path": "'
                 for start in ('"length": 4096, "offset": 0, ', ''))
READER = "Qwen3-4B-Q4_K_M"


def balanced_cases():
    """Six different pairs in each length band, with equal counts of the three tickets."""
    versions = ("lilac", "umber", "plum", "navy", "rose", "aloe", "lime", "clay", "jade",
                "slate", "ruby", "smoke", "sage", "mint", "birch", "pearl", "cedar", "stone")
    for i, current in enumerate(versions):
        prior = versions[(i+7) % len(versions)]
        pair = (
            ((NOW, current, "PASS", "ship"), (NOW, current, "FAIL", "fix")),
            ((PAST, prior, "FAIL", "fix"), (PAST, prior, "PASS", "ship")),
            ((NOW, current, "PASS", "ship"), (NOW, prior, "PASS", "retest")),
            ((NOW, prior, "FAIL", "retest"), (NOW, current, "FAIL", "fix")),
            ((NOW, prior, "PASS", "retest"), (PAST, prior, "PASS", "ship")),
            ((PAST, prior, "FAIL", "fix"), (NOW, prior, "FAIL", "retest")),
        )[i % 6]
        size = (160, 768, 4096)[i//6]
        x, y, z = (f"{stem}{31+i}.txt" for stem in ("moss", "elm", "reef"))
        for j, (rule, tested, status, ticket) in enumerate(pair):
            files = {
                "check.txt": (f"NEXT={x}\nTested build = {tested}\nResult = {status}\n").ljust(size, "."),
                x: (f"NEXT={y}\nIndependent module.\n").ljust(4096 if size == 4096 else 112, "-"),
                y: f"NEXT={z}\nComponent = client\n",
                z: f"NEXT=END\nCurrent build = {current}\n",
            }
            for k, path in enumerate(TICKETS):
                files[path] = ("VELVET", "MAPLE", "FROST")[(k+i) % 3]
            yield dict(id=2*i+j, task=CHAIN+TASK.format(rule=rule), files=files, size=size,
                       fact=f"Tested build = {tested}", ticket=ticket+".txt")


def means(paths):
    """Only candidate scores from the 24 development requests are used, without task labels."""
    rows = [json.loads(s) for p in paths for s in p.read_text(encoding="utf-8").splitlines()]
    if (sorted(r["id"] for r in rows) != list(range(24))
            or any(r["model"] != READER or len(r["logits"]) != 3
                   or not all(map(isfinite, r["logits"])) for r in rows)):
        raise ValueError("Invalid development score set")
    return tuple(mean(r["logits"][i] for r in rows) for i in range(3))


def adjust(scores, ids, bias, enabled):
    """Change only a greedy vote already within the three candidates. Never force a tool call."""
    values = [float(scores[i]) for i in ids]
    if not all(map(isfinite, values)):
        raise ValueError("Non-finite vote")
    raw = int(scores.argmax())
    proposed = max(range(3), key=lambda k: values[k]-bias[k])
    selected = ids[proposed] if enabled and raw in ids else raw
    if selected != raw:
        # Keep the entire multiset of scores and every unrelated token unchanged.
        scores[raw], scores[selected] = scores[selected], scores[raw]
    if int(scores.argmax()) != selected:
        raise ValueError("Ambiguous greedy vote")
    return dict(logits=values, raw=raw, selected=selected, proposed=ids[proposed])


class Reader:
    """Expose the same generation interface as agent.execute, instrumenting one token only."""

    def __init__(self, model, bias, enabled):
        self.model = model
        self.tokenize, self.n_ctx = model.tokenize, model.n_ctx
        self.bias, self.enabled = bias, enabled

        def ids(text):
            return tuple(model.tokenize(text.encode(), add_bos=False, special=True))

        self.prefixes = {ids(p): n for n, p in enumerate(PREFIXES)}
        self.ids = tuple(ids(s)[0] for s in LABELS)
        for p in PREFIXES:
            for path, label, token in zip(TICKETS, LABELS, self.ids):
                suffix = ids(p+path+'"}}\n</tool_call>')
                if ids(label) != (token,) or suffix[:len(ids(p))+1] != ids(p)+(token,):
                    raise ValueError("Unexpected path tokenization")

    def reset(self):
        self.model.reset()
        self.turn = 0
        self.votes = []
        self.ready = False

    def view(self, body):
        shown = present(body, "verbatim")
        self.ready = "Observed data:\n" in shown["input"][-1]["content"]
        return shown

    def __call__(self, tokens, **kwargs):
        turn = self.turn
        self.turn += 1
        if not self.ready:
            return self.model(tokens, **kwargs)
        from llama_cpp import LogitsProcessorList
        errors = []

        def process(history, scores):
            # The binding calls this from C. Report callback errors back in Python.
            try:
                prefix = self.prefixes.get(tuple(history[len(tokens):]))
                if prefix is not None:
                    outcome = adjust(scores, self.ids, self.bias, self.enabled)
                    self.votes.append(dict(turn=turn, prefix=prefix, **outcome))
            except Exception as exc:
                errors.append(exc)
            return scores

        result = self.model(tokens, logits_processor=LogitsProcessorList([process]), **kwargs)
        if errors:
            raise errors[0]
        return result


def generate(args):
    from jinja2.sandbox import ImmutableSandboxedEnvironment
    model, name = local_model(args.model, 8192)
    if name != READER:
        raise ValueError("Expected the pinned 4B model")
    reader = Reader(model, means(args.development), args.condition == "centered")
    template = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True).from_string(
        model.metadata["tokenizer.chat_template"])
    with args.output.open("x", encoding="utf-8") as stream:
        for case in balanced_cases():
            if case["id"] % args.parts != args.part:
                continue
            with tempfile.TemporaryDirectory() as work:
                for key, value in case["files"].items():
                    (Path(work)/key).write_text(value, encoding="utf-8")
                trial = execute(args.peer, work, "default", reader, template, case["task"],
                                capture=True, present=reader.view)
            row = dict(id=case["id"], case_hash=digest(case), model=name, mode="default",
                       condition=args.condition, ids=reader.ids, votes=reader.votes, **trial)
            print(compact(row), file=stream, flush=True)
            print(case["id"], compact(grade(row, case)), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("condition", choices=("raw", "centered"))
    cli.add_argument("--development", nargs="+", type=Path, required=True)
    cli.add_argument("--model", type=Path, required=True)
    cli.add_argument("--peer", type=Path, required=True)
    cli.add_argument("--part", type=int, default=0)
    cli.add_argument("--parts", type=int, default=1)
    args = cli.parse_args()
    if not 0 <= args.part < args.parts <= 36:
        cli.error("Invalid part")
    generate(args)
