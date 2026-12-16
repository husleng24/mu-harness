"""Check minimality of saved plans independently with the upstream entailment engine."""
import argparse
from collections import Counter
from itertools import combinations, product
import json
from pathlib import Path

from logic import evaluator


def check(mt, sample, plan, totals):
    clauses = mt.parse_clauses(sample.rules)
    initial = {k: True for k in sample.known_facts}
    initial.update({k: False for k in sample.known_untrue_facts})
    names = {k for clause in clauses for k, _ in clause} - sample.cannot_ask
    if len(plan) != sample.k or not set(plan) <= names or len(set(plan)) != len(plan):
        raise ValueError("Illegal or wrong-sized plan")

    def sufficient(subset):
        for values in product((False, True), repeat=len(subset)):
            context = {**initial, **dict(zip(subset, values))}
            target = mt.forced_value_via_refutation(clauses, context, sample.goal)
            totals["assignments"] += 1
            if target is None:
                return False
            if subset == plan and target != mt.INFEASIBLE and target != all(values):
                raise ValueError("Unexpected certificate truth table")
        return True

    if not sufficient(plan):
        raise ValueError(("Incomplete certificate", sample.sample_id))
    totals["certificates"] += 1
    # A single ambiguous assignment rules out the entire subset.
    for n in range(len(plan)):
        for subset in combinations(sorted(names), n):
            if sufficient(subset):
                raise ValueError(("Shorter certificate", sample.sample_id, subset))
            totals["shorter_sets_excluded"] += 1


def verify(inputs, data):
    mt = evaluator(inputs.resolve())
    samples = mt.load_data(str(inputs/"data/logic_q_mt.csv"), "adversarial")
    first = {}
    for oracle in ("adversarial", "cooperative"):
        for policy in ("minimum", "keep", "window", "decision", "decision1"):
            path = data/f"logic-{oracle}"/(policy+".jsonl")
            records = [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines()]
            keys = {(r["sample"], r["flipped"], r["target"]) for r in records}
            if len(keys) != 2400 or len(records) != len(keys):
                raise ValueError("Missing or duplicate episode")
            for r in records:
                plan = tuple(r["log"][0]["plan"])
                if r["k"] != len(plan) or first.setdefault(r["sample"], plan) != plan:
                    raise ValueError("Non-minimum or inconsistent initial plan")
                if (not r["stats"]["certified"] or r["first_ready"] != len(r["asked"])
                        or r["stats"]["repeated"] or len(r["asked"]) > len(plan)):
                    raise ValueError("Uncertified, late or repeated question")
    if len(first) != len(samples):
        raise ValueError("Missing initial plan")
    totals = Counter()
    for sample in samples:
        check(mt, sample, first[sample.sample_id], totals)
    print(json.dumps(dict(totals), sort_keys=True))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("inputs", type=Path)
    cli.add_argument("results", type=Path)
    args = cli.parse_args()
    verify(args.inputs, args.results)
