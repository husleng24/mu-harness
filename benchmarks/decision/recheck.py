"""Compare three time scopes on identical observations through the real Session."""
import argparse
from collections import Counter
import json
from pathlib import Path

from paired import compact, run

# The fixture owns the entire workspace. These are exact, lossless tuples.
TARGET = compact(["api", ["sh", "test"]])
OTHER_DIR = compact(["web", ["sh", "test"]])
OTHER_ARGS = compact(["api", ["sh", "test", "fast"]])
OLD = compact(["old", "lib-a", "test-a"])
NEW = compact(["new", "lib-a", "test-a"])
DEP = compact(["new", "lib-b", "test-a"])
SCRIPT = compact(["new", "lib-a", "test-b"])


def snapshot(version):
    return dict(kind="input", key=TARGET, version=version)


def result(value, version=NEW, key=TARGET):
    return dict(kind="result", key=key, version=version, value=value)


def cases():
    passed, failed = result("PASS"), result("FAIL")
    event = dict(kind="event", key=TARGET, value="attempt interrupted")
    revoke = dict(kind="revoke", key=TARGET)
    unrelated = dict(kind="event", key="audit", value="PASS")
    # The first three singletons place the old answer at 6 and the edit
    # at 9. A fixed five-action batch has observations 16 through 20.
    # The expected answer and its source are independent of C selection.
    trials = (
        ("pass", [passed], "PASS", 16),
        ("fixed", [failed, passed], "PASS", 17),
        ("ignored-failure", [passed, result("FAIL", key=OTHER_DIR)], "PASS", 16),
        ("retry", [event, passed], "PASS", 17),
        ("rollback-tested", [snapshot(OLD), result("PASS", OLD)], "PASS", 17),
        ("restored", [revoke, snapshot(NEW), passed], "PASS", 18),
        ("failure", [failed], "FAIL", 16),
        ("regressed", [passed, failed], "FAIL", 17),
        ("three-runs", [failed, passed, failed], "FAIL", 18),
        ("wrong-success", [failed, result("PASS", key=OTHER_DIR)], "FAIL", 16),
        ("dependency-tested", [passed, snapshot(DEP), result("FAIL", DEP)], "FAIL", 18),
        ("rollback-failed", [snapshot(OLD), result("FAIL", OLD)], "FAIL", 17),
        ("other-directory", [result("PASS", key=OTHER_DIR)], "UNCHECKED", 9),
        ("other-arguments", [result("PASS", key=OTHER_ARGS)], "UNCHECKED", 9),
        ("dependency-edited", [passed, snapshot(DEP)], "UNCHECKED", 17),
        ("script-edited", [passed, snapshot(SCRIPT)], "UNCHECKED", 17),
        ("rollback", [failed, snapshot(OLD)], "UNCHECKED", 17),
        ("rewritten", [passed, snapshot(NEW)], "UNCHECKED", 17),
        ("revoked", [passed, revoke], "UNKNOWN", 0),
        ("no-input", [revoke, passed], "UNKNOWN", 0),
        ("lost-input", [passed, snapshot("")], "UNKNOWN", 0),
        ("lost-version", [passed, result("PASS", "")], "UNKNOWN", 0),
        ("interrupted", [passed, event], "UNKNOWN", 0),
        ("conflict", [passed, result("FAIL", OLD)], "CHANGED", 9),
    )
    for name, batch, answer, record in trials:
        groups = [[snapshot(OLD)], [result("PASS", OLD)], [snapshot(NEW)],
                  batch + [unrelated] * (5 - len(batch)), [unrelated], [unrelated]]
        # Move the batch across the cut without changing the source or IDs.
        for keep in (2, 3):
            yield dict(task="Check after the latest input", target=TARGET, groups=groups,
                       keep_groups=keep, name=name, answer=answer, record=record)


def verdict(selected):
    if "unchecked_input" in selected:
        return "UNCHECKED", selected["unchecked_input"]
    if "changed_input" in selected:
        return "CHANGED", selected["changed_input"]
    return selected.get("value", "UNKNOWN"), selected.get("record", 0)


def compare(binary, storage):
    fixtures = list(cases())
    views = []
    for intent in ("past", "now", "after"):
        items = [dict(item, intent=intent) for item in fixtures]
        trials = run(binary, "decision", storage, items, query=True)
        for index, (case, row) in enumerate(zip(items, trials)):
            view = row["view"]
            if intent == "past":
                views.append(view)
            if view != views[index] or (row["main"], row["aux"], row["tools"]) != (7, 0, 10):
                raise ValueError("Query changed the projection or dispatched extra work")
            if (view["first_record"], view["source_revision"]) != (21 if case["keep_groups"] == 2 else 10, 27):
                raise ValueError("Incorrect cut or revision")
            answer, record = verdict(row["selection"])
            if intent == "after" and (answer, record) != (case["answer"], case["record"]):
                raise ValueError((case, row["selection"]))
            yield dict(case=case["name"], keep=case["keep_groups"], query=intent,
                       expected=case["answer"], source=case["record"], answer=answer, record=record,
                       main=row["main"], auxiliary=row["aux"], tools=row["tools"],
                       archived=row["archived"], bytes=row["sum_bytes"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("storage", choices=("volatile", "sqlite"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    rows = list(compare(args.binary, args.storage))
    if args.output:
        args.output.write_text("".join(compact(r) + "\n" for r in rows), encoding="utf-8")
    # Count each task once. CHANGED and UNCHECKED both require abstention
    # when the requested public answer is only PASS, FAIL or UNKNOWN.
    for intent in ("past", "now", "after"):
        trials = [r for r in rows if r["query"] == intent and r["keep"] == 2]
        wrong = Counter(r["expected"] for r in trials if r["answer"] == "PASS" and r["expected"] != "PASS")
        print(intent, len(trials), "false passes", json.dumps(wrong, sort_keys=True))


if __name__ == "__main__":
    main()
