"""Replay MemoryAgentBench FactConsolidation-SH through the compiled session.

Only the English statement adapter and lexical scorer are in Python. This
reports diagnostic exact values and source agreement, not a leaderboard score.
"""
from paired import run
import argparse
from collections import Counter
import csv
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

SHA = "24d5c3f09ce0ce15625cb9f8a98f44f0d864ca6c94d7b4ad04eb697ca3a5ff45"
# Chosen from the 6k context, without consulting the larger answer keys.
DELIMITER = re.compile(
    r" (?:is (?:a citizen of|married to|located in the (?:continent|city) of|"
    r"associated with the sport of|affiliated with the religion of|employed by|famous for)|"
    r"(?:was born|died|worked|was founded) in the city of|"
    r"was (?:founded|performed|developed|written|created) by|was created in the country of|"
    r"plays the position of|works in the field of|speaks the language of|is) "
)
STOP = set("what where which who when is a an the does did do of to are in on by at was were".split())


def words(text):
    return frozenset(re.findall(r"\w+", text.casefold())) - STOP


@dataclass(frozen=True)
class Fact:
    line: int
    key: str
    value: str
    terms: frozenset


def parse(text):
    facts = []
    for i, line in enumerate(text.splitlines()[1:]):
        line = re.sub(r"^\d+\. ", "", line).removesuffix(".")
        match = DELIMITER.search(line)
        if match:
            name = line[:match.end()].rstrip()
            value = line[match.end():]
        else:
            # An unrecognized statement cannot supersede any other statement.
            name = line
            value = ""
        facts.append(Fact(i, name, value, words(name)))
    return facts


def retrieve(terms, facts, newest=True):
    def rank(fact):
        return overlap(terms, fact.terms), fact.line if newest else -fact.line
    return max(facts, key=rank)


def overlap(a, b):
    return len(a & b) / (len(a) + len(b) or 1)


def focused(binary, facts, questions):
    # Rank keys only. Include every tied key AND its entire revision history,
    # so neither the winning row nor its value is selected by this filter.
    keys = {f.key: f.terms for f in facts}
    candidates, fixtures = [], []
    for question in questions:
        terms = words(question)
        scores = {k: overlap(terms, v) for k, v in keys.items()}
        high = max(scores.values())
        found = [f for f in facts if scores[f.key] == high]
        candidates.append(found)
        updates = [dict(kind="result", key=f.key, value=f.value) for f in found]
        fixtures.append(dict(task=question, groups=[updates, [dict(kind="event", key="end")]]))
    results = []
    for row, subset in zip(run(binary, "decision", "volatile", fixtures), candidates, strict=True):
        text = row["view"]["derived_summary"]
        states = json.loads(text)["states"]
        last = max(states, key=lambda s: s["record"])
        selected = subset[last["record"] - len(subset) - 2]
        if last["key"] != selected.key or last.get("last", "") != selected.value:
            raise ValueError("Mismatched observation")
        results.append((selected, len(subset), len(text.encode())))
    return results


def load(file):
    import duckdb
    if hashlib.sha256(file.read_bytes()).hexdigest() != SHA:
        raise ValueError("Unexpected MemoryAgentBench release")
    with duckdb.connect(config={"autoinstall_known_extensions": "false",
                                "autoload_known_extensions": "false", "threads": 1}) as db:
        rows = db.read_parquet(str(file)).fetchall()
    return {meta["source"].rsplit("_", 1)[-1]: (ctx, questions, answers)
            for ctx, questions, answers, meta in rows
            if meta["source"].startswith("factconsolidation_sh_")}


def project(binary, facts):
    # Feed every row before showing any questions. The last marker retains
    # one complete raw group. The fact table is recovered ONLY from C output.
    events = [dict(kind="result", key=f.key, value=f.value) for f in facts]
    groups = [events, [dict(kind="event", key="end")]]
    case = dict(task="Index observations in order.", groups=groups)
    row, = run(binary, "decision", "bulk", [case])
    view = row["view"]
    summary = json.loads(view["derived_summary"])
    if (summary["source_revision"] != 2 * len(facts) + 5 or summary["first_record"] != 2 * len(facts) + 2
            or row["main"] != 3 or row["aux"] or row["tools"] != len(facts) + 1):
        raise ValueError("Wrong shape")
    active = []
    for item in summary["states"]:
        line = item["record"] - len(facts) - 2
        key = item["key"]
        candidate = Fact(line, key, item.get("last", ""), words(key))
        if (not 0 <= line < len(facts) or candidate != facts[line]
                or item["applicability"] != "unknown"):
            raise ValueError("Not an original observation")
        active.append(candidate)
    # Cross-check all keys after the replay. Do not feed control selections
    # into the implementation under test.
    if active != list({f.key: f for f in facts}.values()):
        raise ValueError("Lost, duplicated or stale observation")
    return active, len(view["derived_summary"].encode()), row["us"]


def evaluate(binary, file, output):
    data = load(file)
    dev = set(data["6k"][1])
    results, stats = [], {}
    for name in ("6k", "32k", "64k", "262k"):
        ctx, queries, answers = data[name]
        events = parse(ctx)
        active, size, elapsed = project(binary, events)
        scoped = focused(binary, events, queries)
        rows = []
        for i, (question, truth) in enumerate(zip(queries, answers, strict=True)):
            terms = words(question)
            scan, selected = retrieve(terms, events), retrieve(terms, active)
            oldest = retrieve(terms, events, newest=False)
            candidate, admitted, view_bytes = scoped[i]
            if selected != scan or candidate != scan:
                raise ValueError("Mismatch between complete scan and C-derived memory")
            accepted = {s.strip().casefold() for s in truth}
            # Descriptive error buckets only, after selection is frozen.
            if selected.value.strip().casefold() in accepted:
                outcome = "exact"
            elif not selected.value:
                outcome = "unparsed"
            elif any(f.key == selected.key and f.line < selected.line and
                     f.value.strip().casefold() in accepted for f in events):
                outcome = "earlier_same_key"
            else:
                outcome = "other"
            rows.append(dict(size=name, index=i, in_dev=int(question in dev),
                             scan_line=scan.line, selected_line=selected.line, scoped_line=candidate.line,
                             admitted=admitted, scoped_bytes=view_bytes,
                             correct=int(outcome == "exact"), outcome=outcome,
                             oldest_correct=int(oldest.value.strip().casefold() in accepted)))
        stats[name] = dict(source_rows=len(events), active_rows=len(active), queries=len(rows),
                           outcomes=dict(Counter(x["outcome"] for x in rows)),
                           same_reference=len(rows), exact=sum(x["correct"] for x in rows),
                           oldest_exact=sum(x["oldest_correct"] for x in rows),
                           no_dev_queries=sum(not x["in_dev"] for x in rows),
                           no_dev_exact=sum(x["correct"] for x in rows if not x["in_dev"]),
                           max_admitted=max(x["admitted"] for x in rows),
                           max_scoped_bytes=max(x["scoped_bytes"] for x in rows),
                           view_bytes=size, session_us=elapsed)
        print(name, stats[name], flush=True)
        results.extend(rows)
    output.mkdir(parents=True, exist_ok=True)
    (output/"mab.json").write_text(json.dumps(stats, indent=2) + "\n")
    with (output/"mab.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(results[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("binary", type=Path)
    cli.add_argument("file", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    evaluate(args.binary, args.file, args.output)
