"""Finite evidence acquisition probe. Policies see the current view, never the fixture."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
from itertools import product
import json
import math
from pathlib import Path

from paired import compact
from reader import WEIGHTS, local_model, option_scorer

BITS = tuple(product((0, 1), repeat=2))
FIELDS = {
    "release": dict(tested=("blue", "red"), status=("PASS", "FAIL"),
                    current=("blue", "red"), gate=("PAUSED", "OPEN")),
    "routing": dict(east=("UP", "DOWN"), west=("UP", "DOWN"),
                    owner=("east", "west"), mode=("single", "compare")),
}
RULES = {
    "release": ("If gate is PAUSED, choose hold. If OPEN and tested differs from current, choose retest. "
                "If OPEN and tested matches current, choose ship for PASS or fix for FAIL."),
    "routing": ("In single mode, use only the service named by owner. Choose ship if it is UP or fix if DOWN. "
                "In compare mode, choose hold if east and west have the same status or retest if different."),
}
TICKETS = ("ship", "fix", "hold", "retest")
UNKNOWN = "UNKNOWN"
LETTERS = "ABCDEFG"
RULE_POLICIES = ("all", "fixed", "one", "plan", "keep")
TABLE = ("table", "mean_table")
INDUCED = ("induced", "mean", *TABLE)
MODEL_POLICIES = ("base", "ready", "plan", "force", "keep", *INDUCED)
PHASE_POLICIES = ("obtain", "closed", "decision", "keep_decision", "keep_selected")


@dataclass(frozen=True)
class Plan:
    # Counts sum over equiprobable remaining worlds, not just the next branch.
    covered: int
    cost: int
    questions: tuple
    witness: tuple


def plan(classes, seen, slots):
    """Maximize provable decisions, then minimize total lookups over the four worlds."""
    if (len(classes) != 4 or len(seen) != 2 or any(s not in (None, 0, 1) for s in seen)
            or slots not in (0, 1, 2)):
        raise ValueError("Expected two binary observations and zero to two slots")
    worlds = [i for i, bits in enumerate(BITS) if all(a is None or a == b for a, b in zip(seen, bits))]
    first = worlds[0]
    other = next((i for i in worlds if classes[i] != classes[first]), None)
    if other is None:
        return Plan(len(worlds), 0, (), ())
    best, questions = (0, 0), []
    for i, value in enumerate(seen):
        if value is not None or not slots:
            continue
        children = [plan(classes, seen[:i] + (v,) + seen[i+1:], slots-1) for v in (0, 1)]
        score = (sum(p.covered for p in children), -len(worlds)-sum(p.cost for p in children))
        if score > best:
            best, questions = score, [i]
        elif score == best:
            questions.append(i)
    return Plan(best[0], -best[1], tuple(questions), (BITS[first], BITS[other]))


def partition(flow, public):
    """Class names are local to each partition. They have no mapping to ticket names."""
    key, flag = public
    if flow == "release":
        if flag == "PAUSED":
            return (0, 0, 0, 0)
        return (0, 1, 2, 2) if key == "blue" else (2, 2, 0, 1)
    if flag == "compare":
        return (0, 1, 1, 0)
    return (0, 0, 1, 1) if key == "east" else (0, 1, 0, 1)


def observed(flow, values):
    return tuple(None if v is None else domain.index(v)
                 for domain, v in zip(FIELDS[flow].values(), values[:2]))


def select_evidence(flow, values):
    """Apply the same question plan locally to a fully visible Keep history."""
    if None in values:
        raise ValueError("Expected all observations in the Keep request")
    classes = partition(flow, values[2:])
    selected = (None, None) + values[2:]
    # Read a field only after choosing it from the evidence already selected.
    for left in (2, 1):
        questions = plan(classes, observed(flow, selected), left).questions
        if not questions:
            break
        i = questions[0]
        selected = selected[:i] + (values[i],) + selected[i+1:]
    return selected


def action(flow, values):
    """Rule control only. Read no missing value, including in a short-circuited branch."""
    left, right, key, flag = values
    if flow == "release":
        if flag == "PAUSED":
            return "hold"
        if left is not None and left != key:
            return "retest"
        if left == key and right is not None:
            return {"PASS": "ship", "FAIL": "fix"}[right]
    elif flag == "single":
        return {"UP": "ship", "DOWN": "fix"}[left if key == "east" else right]
    elif left is not None and right is not None:
        return "hold" if left == right else "retest"
    raise ValueError("Cannot choose from incomplete observations")


def infer_classes(flow, public, predictions, shift, average):
    """Predict a class for every hypothetical completion without access to the actual pair."""
    a, b, *_ = FIELDS[flow].values()
    table, prompts_used = [], []
    for pair in product(a, b):
        sums = dict.fromkeys(TICKETS, 0.0)
        for position in range(len(LETTERS)) if average else (shift,):
            order, _, key = prompt(flow, pair+public, 0, position)
            prompts_used.append(key)
            for ticket in TICKETS:
                sums[ticket] += predictions[key]["logits"][order.index(ticket)]
        # The denominator is identical for all tickets. Break exact ties by ticket name order.
        table.append(max(sums, key=sums.get))
    return tuple(table), prompts_used


def decide(flow, values, slots, policy, oldest, predictions=None, shift=0, inferred=None):
    """Return a field to retrieve, a ticket, or UNKNOWN. Only rules break ties by record order."""
    fields = FIELDS[flow]
    keys = tuple(fields)[:2]
    seen = observed(flow, values)
    available = [keys[i] for i in (oldest, 1-oldest) if slots and seen[i] is None]
    if policy not in (MODEL_POLICIES+PHASE_POLICIES if predictions is not None else RULE_POLICIES):
        raise ValueError("Unknown policy")
    if predictions is None or policy not in ("base", "keep"):
        budget = min(1, slots) if policy == "one" else slots
        classes = inferred if policy in INDUCED else partition(flow, values[2:])
        proof = plan(classes, seen, budget)
        optimal = [k for k in available if keys.index(k) in proof.questions]
        if policy in TABLE:
            if proof.witness:
                return optimal[0] if optimal else UNKNOWN
            # Every compatible row now makes the same prediction.
            return next(c for c, pair in zip(classes, BITS)
                        if all(v is None or v == x for v, x in zip(seen, pair)))
    if predictions is None:
        if policy == "all" and available:
            return available[0]
        if not proof.witness:
            return action(flow, values)
        choices = available if policy in ("all", "fixed") else optimal
        return choices[0] if choices else UNKNOWN

    # No policy can remove an individual ticket. All masks operate on the same logits.
    if policy in ("base", "keep"):
        allowed = available + list(TICKETS)
    elif not proof.witness:
        allowed = list(TICKETS)
    else:
        allowed = available if policy == "ready" else optimal
    require_lookup = policy in PHASE_POLICIES and bool(proof.witness)
    if (policy != "force" and not require_lookup) or not allowed:
        allowed = allowed + [UNKNOWN]
    order, _, key = prompt(flow, values, slots, shift, policy)
    scores = predictions[key]["logits"]
    return max((v for v in order if v in allowed), key=lambda v: scores[order.index(v)])


def prompt(flow, values, slots, shift, policy=None):
    if policy == "keep_selected":
        values = select_evidence(flow, values)
    # Keep letter positions fixed when the two unavailable operations disappear.
    complete = (policy in PHASE_POLICIES
                and not plan(partition(flow, values[2:]), observed(flow, values), 0).witness)
    terminal = complete and policy in ("decision", "keep_decision", "keep_selected")
    fields = FIELDS[flow]
    options = tuple(fields)[:2] + TICKETS + (UNKNOWN,)
    order = options[shift:] + options[:shift]
    lines = []
    for k, value in zip(fields, values):
        if terminal and value is None:
            continue
        lines.append(f"{k} = {value}" if value is not None else f"{k} = ? ({' or '.join(fields[k])})")
    if not terminal:
        lines.append(f"Lookups left: {0 if complete and policy == 'closed' else slots}")
    for letter, item in zip(LETTERS, order):
        if terminal and item in fields:
            continue
        label = "look up "+item if item in fields else ("choose "+item if item in TICKETS else item)
        lines.append(f"{letter}. {label}")
    instruction = ("Select the next action. " + RULES[flow] + " A question mark means a missing value. "
                   "Look up one missing value only if needed. Each lookup costs one slot. "
                   "Choose a ticket as soon as it is certain. If you cannot determine it within the budget, "
                   "select UNKNOWN. Reply with one letter only.")
    if terminal:
        instruction = ("Select a ticket. " + RULES[flow] + " All required observations are present. "
                       "Omitted fields cannot change the correct ticket. If you cannot apply the rule, "
                       "select UNKNOWN. Reply with one listed letter only.")
    body = "\n".join(lines)
    text = (f"<|im_start|>system\n{instruction}<|im_end|>\n<|im_start|>user\n{body}<|im_end|>\n"
            "<|im_start|>assistant\n<think>\n\n</think>\n\n")
    return order, text, sha256(text.encode()).hexdigest()


def prompts(terminal=False):
    """Enumerate reachable views independently of labels, policy and lookup order."""
    for flow, fields in FIELDS.items():
        a, b, c, d = fields.values()
        for values in product((None,)+a, (None,)+b, c, d):
            if terminal:
                if not plan(partition(flow, values[2:]), observed(flow, values), 0).witness:
                    for shift in range(len(LETTERS)):
                        _, text, key = prompt(flow, values, 0, shift, "decision")
                        yield key, text
                continue
            # A single visible old field has already consumed one slot.
            for slots in range(2 if values.count(None) == 1 else 3):
                for shift in range(len(LETTERS)):
                    _, text, key = prompt(flow, values, slots, shift)
                    yield key, text


def load_scores(paths, terminal=False):
    rows = [json.loads(s) for p in paths for s in p.read_text(encoding="utf-8").splitlines()]
    index = {r["id"]: r for r in rows}
    models = {r["model"] for r in rows}
    if (len(models) != 1 or not models.issubset(WEIGHTS.values()) or len(index) != len(rows)
            or set(index) != {k for k, _ in prompts(terminal)}):
        raise ValueError("Missing, repeated, mixed or stale predictions")
    for r in rows:
        if (not 0 < r["tokens"] < 4096 or len(r["logits"]) != len(LETTERS)
                or not all(math.isfinite(v) for v in r["logits"])):
            raise ValueError("Invalid scores")
    return models.pop(), index


def infer(args):
    model, name = local_model(args.model, 4096)
    samples = list(prompts(args.terminal))[args.part::args.parts]
    with args.output.open("x", encoding="utf-8") as f:
        for key, text in samples:
            # Do not reuse a prefix across prompts or shard layouts.
            model.reset()
            result = option_scorer(model, LETTERS)(text)
            print(compact(dict(id=key, model=name, **result)), file=f, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--model", type=Path, required=True)
    cli.add_argument("--terminal", action="store_true", help="Score only the separate final decisions")
    cli.add_argument("--parts", type=int, default=1)
    cli.add_argument("--part", type=int, default=0)
    args = cli.parse_args()
    if not 0 <= args.part < args.parts <= sum(1 for _ in prompts(args.terminal)):
        cli.error("Invalid shard")
    infer(args)
