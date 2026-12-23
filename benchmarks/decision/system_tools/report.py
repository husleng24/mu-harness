"""Recompute the hosted study from public synthetic workspaces and metered attempts."""
import collections
import json
import re
from pathlib import Path
import sys

from fixtures import ARMS, compact, completed, grade, schedule
from meter import COST_LIMIT, RATES, UNITS_PER_CNY, unique


def summarize(rows, mode="paid"):
    if any(row["mode"] != mode for row in rows):
        raise ValueError("Mixed real and synthetic evidence")
    attempts, usage, starts, results = {}, {}, {}, {}
    allowed = set(schedule())
    for row in rows:
        kind = row["kind"]
        if kind in ("attempt", "usage"):
            dest = attempts if kind == "attempt" else usage
            key = row["attempt"]
            if key in dest or (row["case"], row["arm"]) not in allowed:
                raise ValueError("Repeated or foreign attempt")
            dest[key] = row
        elif kind in ("trial_start", "trial_result"):
            dest = starts if kind == "trial_start" else results
            key = row["case"], row["arm"]
            if key in dest or key not in allowed:
                raise ValueError("Repeated or foreign trial")
            dest[key] = row
    if len(attempts) > 128 or sorted(attempts) != list(range(1, len(attempts)+1)):
        raise ValueError("Attempt sequence or budget mismatch")
    spent = 0
    for number, attempt in attempts.items():
        item = usage.get(number)
        if not item or "units" not in item:
            if number != len(attempts):
                raise ValueError("Sent after unknown usage")
            continue
        if (item["case"], item["arm"]) != (attempt["case"], attempt["arm"]):
            raise ValueError("Mismatched usage")
        if "units" in item:
            if spent >= COST_LIMIT:
                raise ValueError("Sent after cost threshold")
            if item["units"] != sum(item[k]*rate for k, rate in zip(("hit", "miss", "output"), RATES)):
                raise ValueError("Changed price calculation")
            spent += item["units"]
            if item["cumulative_units"] != spent:
                raise ValueError("Changed cumulative cost")
    if set(usage)-set(attempts) or set(results)-set(starts):
        raise ValueError("Unattributed evidence")
    first = {(a["case"], a["arm"]): a["common_input_sha256"] for a in attempts.values() if a["turn"] == 1}
    for case, _ in schedule():
        if (case, "base") in first and (case, "lean") in first and first[case, "base"] != first[case, "lean"]:
            raise ValueError("Paired initial input differs beyond declarations")
    for key, result in results.items():
        if result["complete"] != completed(result["result"]):
            raise ValueError("Changed completion status")
        linked = [a for a in attempts.values() if (a["case"], a["arm"]) == key]
        if result["complete"] and (not linked or any("units" not in usage.get(a["attempt"], {}) for a in linked)):
            raise ValueError("Completion has unmetered requests")
        for field, value in grade(key[0], result["files"], result["concurrent_edit"], result["complete"]).items():
            if result[field] != value:
                raise ValueError("Changed delivery grade")
    summary = []
    for arm in ARMS:
        requests = [a for a in attempts.values() if a["arm"] == arm]
        measured = [u for u in usage.values() if u["arm"] == arm]
        finished = [r for (case, a), r in results.items() if a == arm]
        trial_requests = {case: sum(a["case"] == case for a in requests) for case, a in schedule() if a == arm}
        if any(n > 16 for n in trial_requests.values()):
            raise ValueError("Per-trial request overrun")
        undeclared_cases = {u["case"] for u in measured if u.get("undeclared")}
        reviews = [v for r in finished for v in r["result"]["reviews"]]
        names = collections.Counter(n for u in measured for n in u.get("call_names", []))
        statuses = collections.Counter(s for r in finished for s in
            re.findall(r"^observation .* status=(\d+) bytes=", r["result"]["diagnostic"], re.M))
        if set(statuses)-{"0", "1", "2"}:
            raise ValueError("Unknown action observation status")
        unknown = sum("units" not in usage.get(a["attempt"], {}) for a in requests)
        known_cost = sum(u.get("units", 0) for u in measured)/UNITS_PER_CNY
        summary.append(dict(arm=arm, started=sum(a == arm for case, a in starts), finished=len(finished),
            ungraded=sum(a == arm for case, a in starts)-len(finished),
            not_started=[case for case, a in schedule() if a == arm and (case, a) not in starts],
            delivered=sum(r["delivered"] for r in finished),
            delivered_without_undeclared=sum(r["delivered"] and r["case"] not in undeclared_cases for r in finished),
            requests=len(requests), trial_requests=trial_requests, unknown_usage=unknown,
            peak_estimate_cny=None if unknown else known_cost, known_peak_estimate_cny=known_cost,
            request_bytes=sum(a["request_bytes"] for a in requests), tool_calls_by_name=dict(names),
            action_errors=statuses["1"], action_denials=statuses["2"], action_observations=sum(statuses.values()),
            call_and_observation_counts_match=(not unknown and len(finished) == sum(a == arm for case, a in starts)
                                               and sum(statuses.values()) == sum(names.values())),
            known_tokens={k: sum(u.get(k, 0) for u in measured) for k in ("hit", "miss", "output")},
            undeclared_calls=sum(len(u.get("undeclared", [])) for u in measured),
            approvals=sum(v["allowed"] for v in reviews), review_bytes=sum(len(compact(v["args"]).encode()) for v in reviews),
            user_note_lost=sum(not r["preserved_note"] for r in finished),
            unrelated_files_changed=sum(not r["preserved_files"] for r in finished)))
    return summary


if __name__ == "__main__":
    path = Path(sys.argv[1])
    mode = "preflight" if len(sys.argv) == 3 and sys.argv[2] == "--preflight" else "paid"
    rows = [json.loads(line, object_pairs_hook=unique) for line in path.read_text().splitlines()]
    for row in summarize(rows, mode):
        print(compact(row))
