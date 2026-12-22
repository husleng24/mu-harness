"""Compare paired work or route runs without loading weights or retaining model text."""
import argparse
import json
from pathlib import Path
import re

import route_trial as route
import work_trial as work
from paired import compact


def is_digest(value):
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{64}", value))


def first_difference(left, right, key):
    """Zero requires two equal, fully observed sequences. A common prefix alone is inconclusive."""
    if not left or not right:
        return None
    for index, (a, b) in enumerate(zip(left, right), 1):
        if key != "body" and (not a["output"] or not b["output"]):
            return None
        if a[key] != b[key]:
            return index
    return 0 if len(left) == len(right) else None


def action_index(row):
    """Link receipts to generated batches. Uncommitted proposals have no receipt number."""
    trace = row["trace"]
    actions = {}
    turn = last = 0
    for step in row["steps"]:
        t, q = step["turn"], step["request"]
        if (type(t) is not int or not 1 <= t <= len(trace) or t < turn or not trace[t-1]["output"] or
                type(q) is not int or (q == 0) != (step["status"] == "uncommitted")):
            raise ValueError("Invalid action origin")
        turn = t
        if q:
            if q <= last:
                raise ValueError("Invalid action order")
            actions[q] = step
            last = q
    return actions


def check_progress(row, actions):
    """A station write can change the count by at most one, including rollbacks."""
    first = previous = count = 0
    for event in row["progress"]:
        q, delta, current = event["request"], event["delta"], event["correct"]
        if (any(type(i) is not int for i in (q, delta, current, event["turn"])) or
                q <= previous or q not in actions or actions[q]["turn"] != event["turn"] or
                actions[q]["op"] not in ("apply_edits", "write_file") or actions[q]["status"] == "denied" or
                abs(delta) > 1 or current != count+delta or not 0 <= current <= route.STATIONS):
            raise ValueError("Invalid station change")
        previous, count = q, current
        if count and not first:
            first = q
    if ((previous, count, first) != (row["last_change"], row["correct"], row["first_correct"]) or
            row["exact"] and count != route.STATIONS):
        raise ValueError("Inconsistent route totals")


def check_delivery(row, case, long):
    flags = ("git", "verified") if long else ("committed", "kept", "checked")
    counts = ("correct",) if long else ("commit", "first_change")
    if (any(type(row[k]) is not bool for k in (*flags, "success", "exact")) or
            any(type(row[k]) is not int or row[k] < 0 for k in
                (*counts, "wrong", "denied", "last_change", "first_correct", "last_pass"))):
        raise ValueError("Invalid effect or outcome type")
    actions = action_index(row)
    passed, changed = row["last_pass"], row["last_change"]
    # Frozen early runs only recorded the last successful check.
    checks = row.get("passed_checks", [passed] if passed else [])
    if not isinstance(checks, list) or (checks[-1] if checks else 0) != passed:
        raise ValueError("Inconsistent verification history")
    previous = 0
    for q in checks:
        if (type(q) is not int or q <= previous or q not in actions or
                actions[q]["op"] != ("check" if long else "verify") or actions[q]["status"] != "ok"):
            raise ValueError("Missing or reordered verification receipt")
        previous = q
    if long:
        check_progress(row, actions)
        if row["verified"] != (passed > changed > 0):
            raise ValueError("Inconsistent route verification")
        success = route.delivered(row)
    else:
        commit = row["commit"]
        if commit and (commit not in actions or actions[commit]["op"] != "commit" or actions[commit]["status"] != "ok"):
            raise ValueError("Missing commit receipt")
        if (row["checked"] != (row["exact"] and passed > changed) or row["committed"] and row["kept"] or
                row["wrong"] != sum(a["op"] == "edit_other" for a in row["steps"])):
            raise ValueError("Inconsistent workspace outcome")
        # Every work fixture starts with an incorrect target.
        missing = work.delivery.first_missing(bool(row["first_change"]), row["exact"], row["checked"], row["stop"])
        missing = missing or work.delivery_failure(row, case["commit"])
        if row["first_missing"] != missing:
            raise ValueError("Inconsistent failure stage")
        success = missing is None
        if success:
            for q in (row["first_change"], row["first_correct"], changed):
                if q not in actions or actions[q]["op"] != "edit_target" or actions[q]["status"] == "denied":
                    raise ValueError("Missing target edit receipt")
            if not row["first_change"] <= row["first_correct"] <= changed:
                raise ValueError("Inconsistent repair order")
    if row["success"] != success:
        raise ValueError("Inconsistent delivery")


def validate(row, case, long):
    """Check the run identity and accounting. Effects are graded in the live workspace only."""
    budget = route.BUDGET if long else work.SHORT
    fingerprint = work.delivery.digest(compact(case).encode())
    trace = row["trace"]
    if (row["case" if long else "fingerprint"] != fingerprint or row["options"] != [] or
            row["profile"] not in (("checkpoint",) if long else ("decision", "checkpoint")) or
            row["model"] not in work.WEIGHTS.values() or not is_digest(row["peer"]) or
            row["context"] != (32768 if long else 8192) or row["output_limit"] != budget.output or
            type(row["requests"]) is not int or row["requests"] != len(trace) or len(trace) > budget.requests):
        raise ValueError("Mismatched fixture, configuration or request count")
    for i, event in enumerate(trace, 1):
        tokens, output = event["input"], event["output"]
        if (type(event["turn"]) is not int or event["turn"] != i or
                not is_digest(event["body"]) or not is_digest(event["prompt"]) or
                type(tokens) is not int or tokens <= 0 or type(output) is not int or not 0 <= output <= budget.output or
                (not is_digest(event["reply"]) if output else event["reply"] is not None)):
            raise ValueError("Invalid model trace")
        overflow = tokens + budget.output > row["context"]
        if overflow != (i == len(trace) and row["stop"] == "context_limit") or (overflow and output):
            raise ValueError("Invalid generation boundary")
    if (type(row["inputs"]) is not int or type(row["outputs"]) is not int or
            row["inputs"] != sum(t["input"] for t in trace) or row["outputs"] != sum(t["output"] for t in trace) or
            (not long and row["hashes"] != [t["body"] for t in trace])):
        raise ValueError("Inconsistent request or token totals")
    rebuilds = 0
    if long:
        turn = revision = 0
        for event in row["rebuilds"]:
            if (type(event["turn"]) is not int or type(event["revision"]) is not int or
                    not (turn < event["turn"] <= len(trace) and revision < event["revision"])):
                raise ValueError("Invalid checkpoint order")
            turn, revision = event["turn"], event["revision"]
            rebuilds += trace[turn-1]["output"] > 0
    check_delivery(row, case, long)
    return dict(id=row["id"], stop=row["stop"], success=row["success"], requests=len(trace),
                decoded=sum(t["output"] > 0 for t in trace), decoded_rebuilds=rebuilds if long else None)


def report(rows, suite):
    if suite not in ("work", "route"):
        raise ValueError("Unknown suite")
    long = suite == "route"
    cases = [route.fixture(i) for i in (0, 1)] if long else list(work.cases())
    records, settings, trials = {}, None, []
    for row in rows:
        idx = row["id"]
        if type(idx) is not int or idx not in range(len(cases)) or idx in records:
            raise ValueError("Unexpected or repeated position")
        config = {k: row[k] for k in ("model", "peer", "profile", "context", "output_limit")}
        if settings is not None and config != settings:
            raise ValueError("Mixed experiment")
        settings = config
        trials.append(validate(row, cases[idx], long))
        records[idx] = row
    pairs = []
    for idx in range(0, len(cases), 2):
        ids = [idx, idx+1]
        left, right = (records.get(i, {}).get("trace") for i in ids)
        complete = all(i in records and records[i]["success"] for i in ids)
        pairs.append(dict(ids=ids, success=complete, **{"first_"+k: first_difference(left, right, k)
                                                      for k in ("body", "prompt", "reply")}))
    result = dict(suite=suite, settings=settings, planned=len(cases), recorded=len(records),
                  missing=sorted(set(range(len(cases)))-records.keys()), successes=sum(t["success"] for t in trials),
                  complete_pairs=sum(p["success"] for p in pairs), pairs=pairs, trials=sorted(trials, key=lambda t: t["id"]))
    if records:
        result["recorded_usage"] = {k: sum(r[k] for r in records.values()) for k in ("requests", "inputs", "outputs")}
    if long:
        for length in (32, 64):
            result["successes_"+str(length)] = sum(t["success"] and t["decoded"] >= length and
                                                  t["decoded_rebuilds"] >= 2 for t in trials)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("work", "route"))
    parser.add_argument("results", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        rows = (json.loads(line, object_pairs_hook=work.agent.unique)
                for path in args.results for line in path.read_text(encoding="utf-8").splitlines())
        result = report(rows, args.suite)
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        parser.error(f"Invalid trial data: {exc}")
    print(compact(result))
    if result["missing"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
