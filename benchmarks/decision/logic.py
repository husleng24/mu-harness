"""Offline symbolic policy for the public MT-InfoSeek Logic-Q-MT evaluator. See sufficiency.md."""
import argparse
import asyncio
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import random
import re
import sys
from types import SimpleNamespace

from paired import compact, run

# Pin the unmodified data, rollout and independent semantic evaluator before importing them.
UPSTREAM = {
    "data/logic_q_mt.csv": "4ecad93ad16d5b9622ac25eaa3b41508230c4715d53daf7142a22e783387ca1b",
    "logic_q_mt/evaluation/multiturn_eval.py": "e4c190cfadc13ae0abb7ec5287e1016883d1ddbc04cf0c4f858bd410db6ae1b0",
    "logic_q_mt/data_generation/SimpleLogic/horn_sat_utils.py":
        "beb32ae9f5803916ec588945294a27e55556d00b1d6b5c1850704caf5eca0986",
}
BUDGET = 10
POLICIES = ("random", "first", "prune", "minimum", "keep", "window", "decision", "window1", "decision1")


def closure(rules, facts):
    result = set(facts)
    previous = -1
    while previous != len(result):
        previous = len(result)
        for premises, conclusion in rules:
            if premises <= result:
                result.add(conclusion)
    return result


def solve(rules, goal, forbidden, positive, negative, policy):
    """Decide what follows, or find a distinguishing question. No k, world or target value."""
    a = closure(rules, positive)
    if a & negative:
        raise ValueError("Contradictory facts")
    if goal in a:
        return True, ()
    b = closure(rules, a | {goal})
    if b & negative:
        return False, ()
    # The least positive model contains every atom that can help on its path.
    available = sorted(b - a - forbidden - {goal})
    if policy == "first" and available:
        return None, (available[0],)
    if goal not in closure(rules, a.union(available)):
        return None, ()
    if policy == "prune":
        needed = set(available)
        for x in available:
            if goal in closure(rules, a | (needed - {x})):
                needed.remove(x)
        return None, tuple(sorted(needed))
    for size in range(1, min(len(available), BUDGET)+1):
        for subset in combinations(available, size):
            if goal in closure(rules, a.union(subset)):
                return None, subset
    return None, ()


@lru_cache(maxsize=1500)
def problem(system, user):
    """Decode only the published text grammar. A flipped implication can reverse on rendering."""
    clauses = []
    for line in system.splitlines():
        if line.startswith("If Alice is "):
            match = re.fullmatch(r"If Alice is (.+), then Alice is (.+)\.", line)
            premises, conclusion = match.groups()
            # The premises are negated when an implication is written as a clause.
            clause = [(x.removeprefix("not "), x.startswith("not ")) for x in premises.split(" and ")]
            clause.append((conclusion.removeprefix("not "), not conclusion.startswith("not ")))
            clauses.append(clause)
    if not clauses:
        raise ValueError("Missing rules")
    invert = any(sum(v for _, v in c) != 1 for c in clauses)
    rules = []
    for c in clauses:
        head, = [x for x, sign in c if sign != invert]
        rules.append((frozenset(x for x, sign in c if sign == invert), head))
    facts, banned, question = user.split("\n\n")
    goal = re.fullmatch(r"Is Alice ([a-z-]+)\?", question)[1]
    forbidden = frozenset(banned.splitlines()[1].removesuffix(".").split(", "))
    known = []
    if facts != "No facts are currently known about Alice.":
        for line in facts.splitlines():
            neg, key = re.fullmatch(r"Alice is (not )?([a-z-]+)\.", line).groups()
            known.append((key, not neg))
    if goal not in forbidden:
        raise ValueError("Unexpected question contract")
    return rules, goal, forbidden, tuple(known), invert


def observation(text):
    match = re.fullmatch(r"(Yes|No), Alice is (not )?([a-z-]+)\.", text)
    if not match or (match[1] == "Yes") == bool(match[2]):
        raise ValueError(("Unexpected reply", text))
    return match[3], match[1] == "Yes"


@lru_cache(maxsize=32768)
def projected(binary, mode, history):
    """Replay the observed prefix, never an answer key. No transcript fallback in the policy."""
    keep = 1 if mode.endswith("1") else 2
    mode = mode.removesuffix("1")
    if not history or mode not in ("decision", "keep", "window"):
        return history, None, 0
    groups = [[dict(kind="result", key=k, version="1", value="yes" if v else "no")] for k, v in history]
    row, = run(binary, mode, "volatile", [dict(task="Alice", groups=groups, keep_groups=keep)])
    view = row["view"]
    data = {}
    if view["derived_summary"]:
        for state in json.loads(view["derived_summary"])["states"]:
            data[state["key"]] = state["last"]
    for record in view["records"]:
        if record["kind"] == "observation":
            fact = json.loads(record["output"])
            if record["status"] != "ok" or data.setdefault(fact["key"], fact["value"]) != fact["value"]:
                raise ValueError("Unexpected or inconsistent record")
    visible = tuple((k, {"yes": True, "no": False}[v]) for k, v in data.items())
    # Window cuts only ABOVE trigger_groups, set to keep+1 by decision_replay.
    start = 0
    if mode == "window":
        for end in range(1, len(history)+1):
            if end-start > keep+1:
                start = end-keep
    expected = history[start:]
    if dict(visible) != dict(expected):
        raise ValueError("Observation projection changed")
    wire = compact(view).encode()
    return visible, sha256(wire).hexdigest(), len(wire)


def respond(messages, policy, binary):
    rules, goal, forbidden, known, invert = problem(messages[0]["content"], messages[1]["content"])
    replies = tuple(observation(m["content"].split("\n\n")[0]) for m in messages[2:] if m["role"] == "user")
    seen, digest, size = projected(binary, policy, replies)
    yes = {k for k, v in known+seen if v != invert}
    no = {k for k, v in known+seen if v == invert}
    answer, questions = solve(rules, goal, forbidden, yes, no, policy)
    if answer is not None:
        text = "Answer: "+("" if answer != invert else "not ")+goal
    elif len(replies) == BUDGET:
        # The upstream protocol forces a binary answer. This guess never counts as certified.
        text = "Answer: "+goal
    elif questions:
        text = "Question: Is Alice "+questions[0]+"?"
    else:
        raise ValueError("No proof in the search budget")
    return dict(text=text, proof=answer is not None, plan=questions, view=digest, bytes=size)


def evaluator(root):
    """Load the published evaluator with its unused remote-provider imports disconnected."""
    for name, expected in UPSTREAM.items():
        if sha256((root/name).read_bytes()).hexdigest() != expected:
            raise ValueError("Changed MT-InfoSeek input: "+name)
    sys.path.insert(0, str(root/"logic_q_mt/evaluation"))
    sys.modules["model_registry"] = SimpleNamespace()
    sys.modules["model_utils"] = SimpleNamespace(cached_generate=None, load_cache_file=None, async_generate_single=None)
    sys.modules["evaluators.evaluator"] = SimpleNamespace(Evaluator=None)
    import multiturn_eval
    return multiturn_eval


async def episode(mt, sample, world, flipped, oracle, policy, binary):
    log = []

    async def local(*, messages, **unused):
        step = respond(messages, policy, binary)
        log.append(step)
        return SimpleNamespace(text=step["text"], cot="", num_thinking_tokens=0)

    mt.async_generate_single = local
    result = await mt.run_episode_async(policy, 0, sample, world, str(BUDGET), 1, None, None, {},
                                        oracle_type=oracle, is_flipped=flipped, seed=42)
    questions = result.questions_asked
    if not result.answered or len(questions) > BUDGET or result.budget_violated:
        raise ValueError(("Incomplete episode", sample.sample_id, result.termination_reason))
    determined = [i+1 for i, t in enumerate(result.turn_logs) if not t.is_ambiguous]
    proof = bool(determined) if policy == "random" else log[-1]["proof"]
    if proof and (not result.correct or not determined):
        raise ValueError(("False claim of sufficiency", sample.sample_id))
    if policy != "random":
        if len(log) != len(questions)+1 or any(x["plan"][0] != q for x, q in zip(log, questions)):
            raise ValueError("Unexpected retries or question parsing")
    stats = dict(episodes=1, correct=int(result.correct), certified=int(proof), guesses=int(not proof),
                 questions=len(questions), repeated=len(questions)-len(set(questions)),
                 late=len(questions)-determined[0] if determined else 0, view_bytes=sum(s["bytes"] for s in log))
    row = dict(sample=sample.sample_id, flipped=flipped, target=world.target_value, k=sample.k,
               asked=questions, replies=[t.oracle_answer for t in result.turn_logs],
               answer=result.final_answer, first_ready=determined[0] if determined else None, log=log, stats=stats)
    return result, row


async def evaluate(args):
    mt = evaluator(args.source.resolve())
    samples = mt.load_data(str(args.source/"data/logic_q_mt.csv"), args.oracle)
    if len(samples) != 600 or len({s.sample_id for s in samples}) != 600:
        raise ValueError("Unexpected problem count")
    both = (samples, [mt.create_flipped_sample(s) for s in samples])
    args.output.mkdir()
    for policy in args.policies:
        random.seed(42)
        totals, report = Counter(), []
        with (args.output/(policy+".jsonl")).open("x", encoding="utf-8") as f:
            for flipped, batch in enumerate(both):
                results = []
                for sample in batch:
                    for world in sample.worlds:
                        result, row = await episode(mt, sample, world, bool(flipped), args.oracle, policy, args.binary)
                        print(compact(row), file=f)
                        results.append(result)
                        totals.update(row["stats"])
                report.append(mt.compute_metrics(results, batch))
        summaries = dict(oracle=args.oracle, policy=policy, counts=totals, original=report[0], flipped=report[1])
        (args.output/(policy+".json")).write_text(compact(summaries)+"\n", encoding="utf-8")
        print(args.oracle, policy, compact(totals), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("binary", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--oracle", choices=("adversarial", "cooperative"), required=True)
    cli.add_argument("--policies", choices=POLICIES, nargs="+", default=POLICIES)
    asyncio.run(evaluate(cli.parse_args()))
