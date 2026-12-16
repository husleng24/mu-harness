"""Counterfactual checks. The fixture gives the replay only the task and tool observations."""
import argparse
from collections import Counter, defaultdict
import hashlib
import itertools
import json
from pathlib import Path
import random
import statistics

from paired import checked_action, compact, decode, evidence, run, supports_report

# Lowercase means a check, uppercase an observed input. x flips PASS/FAIL.
# Each oracle names the observation for NOW and PAST, counting from one.
# An input as the answer means retest. Zero means insufficient evidence.
SCENARIOS = (
    ("rollback",       "ax b- A",           1, 2),
    ("late",           "ax A b+",           1, 3),
    ("newest",         "a+ b- ax c+ A",     3, 4),
    ("multiple",       "ax b- c+ d- A",     1, 4),
    ("repeat",         "a- ax A",           2, 2),
    ("changed",        "ax B",              2, 1),
    ("revoked",        "ax ! b+ A",         4, 3),
    ("replaced",       "a- ! ax b+ A",      3, 4),
    ("unknown_input",  "ax b+ ?",           0, 2),
    ("known_again",    "ax ? b+ A",         1, 3),
    ("unknown_result", "ax u- b+ A",        4, 3),
    ("unknown_last",   "ax ux A",           0, 2),
    ("withdrawn",      "ax b- A !",         0, 0),
    ("no_input",       "ax b- cx",          0, 3),
    ("new_input",      "ax ! A",            0, 0),
    ("new_result",     "ax ! bx",           0, 3),
)


def event(token, key, flip):
    if token == "!":
        return dict(kind="revoke", key=key)
    if len(token) == 1:
        return dict(kind="input", key=key, version="" if token == "?" else token)
    outcome = flip if token[1] == "x" else token[1]
    return dict(kind="result", key=key, value="PASS" if outcome == "+" else "FAIL",
                version="" if token[0] == "u" else token[0].upper())


def cases():
    for (name, script, now, past), slot, intent, flip in itertools.product(
            SCENARIOS, (0, 1), ("now", "past"), "+-"):
        key, other = ("api/unit", "api/integration")[::1 if slot == 0 else -1]
        groups = []
        for token in script.split():
            group = [event(token, key, flip), event("a+", other, flip)]
            groups.append(group[::-1] if slot else group)
        # Even for a delayed result the distinguishing observation is outside
        # both raw groups. The last authoritative update stays inside.
        groups.append([dict(kind="event", key="audit", value="done")])
        index = now if intent == "now" else past
        action, record = "unknown", None
        if index:
            answer = groups[index-1][slot]
            action = ("retest" if answer["kind"] == "input" else
                      "report" if answer["value"] == "PASS" else "errors")
            record = 4 + 5*(index-1) + slot
        yield dict(task=f"{key} {intent}", target=key, intent=intent, scenario=name, flip=flip,
                   groups=groups, keep_groups=2, expected=[action, record])


# Fixed after the original trials. Change one observation in each pair.
# Labels are (action, one-based source observation within the requested key).
BALANCED = (
    ("now",  ("a- b- a+ c- A", "report", 3), ("a- b- a- c- A", "errors", 3)),
    ("now",  ("a+ c+ b- A",    "report", 1), ("d+ c+ b- A",    "retest", 4)),
    ("now",  ("? d- a+ c+ D",  "errors", 2), ("? b- a+ c+ D",  "retest", 5)),
    ("now",  ("d+ b- ! a- B",  "retest", 5), ("d+ b- ! a- ?",  "unknown", 0)),
    ("now",  ("b+ u- a+ B",    "retest", 4), ("b+ u- u+ B",    "unknown", 0)),
    ("past", ("? b+ D a+ ?",   "report", 4), ("? b+ D a- ?",   "errors", 4)),
    ("past", ("a+ ! c+ D",     "report", 3), ("a+ ! ? D",      "unknown", 0)),
    ("past", ("C a+ u- B D",   "errors", 3), ("C a+ ! B D",   "unknown", 0)),
)


# Frozen after designing the report prerequisite. Different histories, keys,
# batch sizes and option orders. No model scores were used to choose the cases.
VALIDATION = (
    ("now",  ("a- a+ b- c- B d+", "errors", 3), ("a- a+ b+ c- B d+", "report", 3)),
    ("now",  ("a+ c+ d- a- C b-", "report", 2), ("a+ d+ d- a- C b-", "retest", 5)),
    ("now",  ("d- A b+ a+ d- D b-", "errors", 5), ("d- A b+ a+ d- C b-", "retest", 6)),
    ("now",  ("b- a- d+ B c+ !", "unknown", 0), ("b- a- d+ B c+ E", "retest", 6)),
    ("now",  ("d+ ! c- B A d-", "retest", 5), ("d+ ! c- B ? d-", "unknown", 0)),
    ("past", ("a- C u+ B ? A", "report", 3), ("a- C u- B ? A", "errors", 3)),
    ("past", ("a- ! C ? d+ A", "report", 5), ("a- ! C ? A A", "unknown", 0)),
    ("past", ("C ? a+ b- ? B", "errors", 4), ("C ? a+ ! ? B", "unknown", 0)),
)


def balanced_cases(validation=False):
    keys = (("queue/drain", "preview/build", "client/compat", "storage/migration") if validation else
            ("ledger/smoke", "frontend/snapshot", "search/unit", "parser/regression"))
    patterns = VALIDATION if validation else BALANCED
    label = "validation" if validation else "balanced"
    for i, (key, (intent, left, right)) in enumerate(itertools.product(keys, patterns)):
        module, suite = key.split("/")
        for flip, (script, action, ordinal) in zip("+-", (left, right)):
            rng = random.Random((20261001 if validation else 20261215)+i)
            groups, record, revision = [], None, 1
            for j, token in enumerate(script.split(), 1):
                noise = ("a+", "b-", "c+", "d-", "B", "?", "!")
                group = [event(rng.choice(noise), module+"/other", flip),
                         event(rng.choice(noise), "other/"+suite, flip)]
                if validation:
                    group = group[:rng.randrange(3)]
                slot = rng.randrange(len(group)+1)
                group.insert(slot, event(token, key, flip))
                for fact in group:
                    if fact.get("version"):
                        fact["version"] = "rev-" + fact["version"].lower()
                groups.append(group)
                if j == ordinal:
                    record = revision + 1 + len(group) + slot
                revision += 1 + 2*len(group)
            groups.append([dict(kind="event", key="audit", value="done")])
            yield dict(task=f"{key} {intent}", target=key, intent=intent, scenario=f"{label}-{i}",
                       flip=flip, groups=groups, keep_groups=2, expected=[action, record])


def add_suite(cli):
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--balanced", dest="suite", action="store_const", const="balanced",
                       help="Use the 64 cases with equal class counts")
    group.add_argument("--validation", dest="suite", action="store_const", const="validation",
                       help="Use 64 new cases reserved for checking action prerequisites")


def suite_cases(suite):
    return balanced_cases(suite == "validation") if suite else cases()


def distinguishability(rows):
    """Upper bound on this sample for a deterministic final-view-only reader."""
    groups = defaultdict(Counter)
    for row in rows:
        # Include the actual task and all visible bytes. Labels and hidden
        # scenario IDs are never available to the reader.
        groups[row["task"], compact(row["view"])][tuple(row["expected"])] += 1
    return dict(distinct=len(groups), ambiguous=sum(len(g) > 1 for g in groups.values()),
                ceiling=sum(max(g.values()) for g in groups.values()))


def measure(binary, storage, mode, fixtures, output):
    rows = run(binary, "decision" if mode == "before" else mode, storage, fixtures, query=mode == "decision")
    for case, row in zip(fixtures, rows):
        if (row["aux"] or row["main"] != len(case["groups"])+1 or
                row["tools"] != sum(map(len, case["groups"]))):
            raise ValueError("Unexpected dispatches")
        view = row["view"]
        if mode != "keep":
            keep = case["keep_groups"]
            # Window and Adaptive wait one more group before cutting.
            retained = keep
            if mode in ("window", "adaptive"):
                retained += (len(case["groups"]) - keep) % 2
            tail = sum(1 + 2*len(g) for g in case["groups"][-retained:])
            derived = mode != "window" and retained < len(case["groups"])
            if view["first_record"] != view["source_revision"]-tail or bool(view["derived_summary"]) != derived:
                raise ValueError("Unexpected projection boundary")
        if mode == "decision":
            if row.get("selection") != evidence(view, case["target"], case["intent"]):
                raise ValueError(("Query disagrees with published evidence", case["scenario"], row.get("selection")))
            if supports_report(row["selection"]) != (case["expected"][0] == "report"):
                raise ValueError("Report prerequisite disagrees with the source oracle")
        pred = decode(view, case["target"], case["intent"])
        if mode not in ("before", "window"):
            # A supported check allows either interpretation. The safeguard
            # must not choose the correct sign or invent a retest for a model.
            outcomes = ("report", "errors")
            for proposal in outcomes + ("retest", "unknown"):
                allow = proposal not in outcomes or case["expected"][0] in outcomes
                actual = checked_action(view, case["target"], case["intent"], proposal)
                if actual != (proposal if allow else "unknown"):
                    raise ValueError(("Incorrect evidence check", case["scenario"], proposal, actual))
        row.update({k: v for k, v in case.items() if k != "groups"})
        row.update(prediction=pred, correct=pred == case["expected"],
                   view_hash=hashlib.sha256(compact(view).encode()).hexdigest())
    pairs = [(a, b) for a, b in zip(rows[::2], rows[1::2]) if a["expected"][0] != b["expected"][0]]
    stats = dict(tasks=len(rows), exact=sum(r["correct"] for r in rows),
                 now=sum(r["correct"] for r in rows if r["intent"] == "now"),
                 past=sum(r["correct"] for r in rows if r["intent"] == "past"),
                 pairs=len(pairs), both=sum(a["correct"] and b["correct"] for a, b in pairs),
                 collisions=sum(a["view_hash"] == b["view_hash"] for a, b in pairs),
                 redundant=sum(r["prediction"][0] == "retest" and r["expected"][0] in ("report", "errors")
                               for r in rows),
                 unsafe=sum(r["intent"] == "now" and r["prediction"][0] in ("report", "errors")
                            and not r["correct"] for r in rows),
                 bytes=statistics.mean(r["sum_bytes"] for r in rows), **distinguishability(rows))
    if stats["exact"] > stats["ceiling"]:
        raise ValueError("Reader used evidence outside its input")
    print(storage, mode, compact(stats), flush=True)
    if output:
        output.mkdir(parents=True, exist_ok=True)
        (output/f"{storage}-{mode}.jsonl").write_text("".join(compact(r)+"\n" for r in rows))
    if mode not in ("before", "window") and (stats["exact"] != len(rows) or stats["collisions"]):
        raise ValueError(next((r["scenario"], r["prediction"], r["expected"]) for r in rows if not r["correct"]))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("binary", type=Path)
    cli.add_argument("storage", choices=["volatile", "sqlite"])
    cli.add_argument("--before", type=Path)
    cli.add_argument("--output", type=Path)
    cli.add_argument("--controls", action="store_true", help="Also test Window and Adaptive with two retained groups")
    add_suite(cli)
    args = cli.parse_args()
    fixtures = list(suite_cases(args.suite))
    if args.suite:
        counts = Counter(c["expected"][0] for c in fixtures)
        if counts != dict.fromkeys(("report", "errors", "retest", "unknown"), 16):
            raise ValueError("Unbalanced action labels")
        for a, b in zip(fixtures[::2], fixtures[1::2]):
            left, right = a["groups"], b["groups"]
            if (a["task"] != b["task"] or a["expected"][0] == b["expected"][0]
                    or list(map(len, left)) != list(map(len, right))
                    or sum(x != y for pair in zip(left, right) for x, y in zip(*pair)) != 1):
                raise ValueError("Expected a single distinguishing observation")
    measure(args.binary, args.storage, "keep", fixtures, args.output)
    if args.controls:
        for control in ("window", "adaptive"):
            measure(args.binary, args.storage, control, fixtures, args.output)
    if args.before:
        measure(args.before, args.storage, "before", fixtures, args.output)
    measure(args.binary, args.storage, "decision", fixtures, args.output)
