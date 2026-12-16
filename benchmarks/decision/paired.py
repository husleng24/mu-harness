"""Score the actual C projections. No answer labels are sent to the replay process."""
import argparse
import hashlib
import itertools
import json
import math
import statistics
import subprocess
from pathlib import Path

MODES = ("keep", "window", "adaptive", "decision", "focused")
KEYS = ("api/unit", "web/unit")


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def run(binary, mode, storage, fixtures, *, query=False):
    payload = []
    for item in fixtures:
        case = dict(task=item["task"], groups=[[compact(e) for e in g] for g in item["groups"]])
        if query:
            case.update(query_key=item["target"], query_time=item["intent"])
        if mode == "focused":
            case["focus"] = item["target"]
        if mode != "keep" and "keep_groups" in item:
            case["keep_groups"] = item["keep_groups"]
        payload.append(compact(case) + "\n")
    command = [binary, "decision" if mode == "focused" else mode, storage]
    raw = subprocess.check_output(command, input="".join(payload), text=True, timeout=180)
    rows = [json.loads(s) for s in raw.splitlines()]
    if len(rows) != len(fixtures):
        raise ValueError("Incomplete replay")
    return rows


def cases():
    for target, intent, order, late, passed, changed in itertools.product(
            KEYS, ("now", "past"), range(2), range(2), range(2), range(2)):
        keys = KEYS[::(-1 if order else 1)]
        old, latest, updates = [], [], []
        for key in keys:
            ok = passed if key == target else order
            change = changed if key == target else late
            old.append(dict(kind="result", key=key, value="FAIL" if ok else "PASS", version="v0"))
            latest.append(dict(kind="result", key=key, value="PASS" if ok else "FAIL", version="v1"))
            latest.append(dict(kind="input", key=key, version="v2" if change or late else "v1"))
            if late:
                updates.append(dict(kind="input", key=key, version="v2" if change else "v1"))
        # The same module's other suite cannot replace its unit result.
        latest.append(dict(kind="result", key="api/integration", value="PASS", version="v9"))
        if not updates:
            updates.append(dict(kind="event", key="audit", value="end"))
        groups = [old, latest, updates]
        # Independent oracle. Source offsets follow the fixed batch layout.
        position = keys.index(target)
        test_record = 12 + 2 * position
        head_record = (20 + position) if late else test_record + 1
        op = "retest" if intent == "now" and changed else "report" if passed else "errors"
        ref = head_record if op == "retest" else test_record
        yield dict(target=target, intent=intent, order=order, late=late, passed=passed, changed=changed,
                   task=f"{target} {intent}", groups=groups, expected=[op, ref])


def check_source(case, view):
    """Check all batches against the feed, then derive provenance from the actual log."""
    rows = view["records"]
    pos = request = 0
    latest = {}
    for group in case["groups"]:
        request += 1
        decision = rows[pos]
        if (decision["kind"], decision["request"]) != ("decision", request):
            raise ValueError("Missing batch decision")
        for i, event in enumerate(group, 1):
            call = rows[pos+i]
            seen = rows[pos+len(group)+i]
            if (call["kind"], call["request"], call["action"], call["name"]) != (
                    "proposal_not_authorization", request, i, "next"):
                raise ValueError("Unexpected proposal")
            if (seen["kind"], seen["request"], seen["model_request"], seen["action"],
                    seen["status"], json.loads(seen["output"])) != (
                    "observation", request+i, request, i, "ok", event):
                raise ValueError("Mismatched observation")
            latest[event["key"], event["kind"]] = seen["record"]
        pos += 1 + 2*len(group)
        request += len(group)
    if (pos != len(rows) or view["source_revision"] != pos+1 or view["first_record"] != 1 or
            any(r["record"] != i for i, r in enumerate(rows, 1))):
        raise ValueError("Unexpected source range")
    op, record = case["expected"]
    if latest[case["target"], "input" if op == "retest" else "result"] != record:
        raise ValueError("Wrong reference in oracle")


def evidence(view, key, intent):
    """Select a visible result or the changed input, without choosing an operation."""
    derived = json.loads(view["derived_summary"] or "{}")
    if derived.get("kind") == "mu_decision":
        if (derived["source_revision"], derived["first_record"]) != (view["source_revision"], view["first_record"]):
            raise ValueError("Mismatched snapshot")
        state = next((r for r in derived["states"] if r["key"] == key), {})
    else:
        # The full-record control independently indexes all eligible evidence.
        versions, result, current = {}, None, None
        for record in derived.get("records", []) + view["records"]:
            if record["kind"] != "observation" or record["status"] != "ok":
                continue
            e = json.loads(record["output"])
            if e["key"] != key:
                continue
            if e["kind"] == "revoke":
                versions, result, current = {}, None, None
            elif e["kind"] == "result":
                result = dict(**e, record=record["record"])
                if e["version"]:
                    versions[e["version"]] = result
                else:
                    versions.clear()
            elif e["kind"] == "input":
                current = dict(**e, record=record["record"])
        state = {}
        if result:
            state = dict(last=result.get("value"), record=result["record"])
            if current and current["version"] and result["version"]:
                state.update(input_record=current["record"],
                             applicability="match" if result["version"] == current["version"] else "changed")
                if current["version"] in versions:
                    state["current"] = versions[current["version"]]
    if intent == "now" and "current" in state:
        state = dict(last=state["current"].get("value"), record=state["current"]["record"],
                     applicability="match")
    if intent == "now" and state.get("applicability") == "changed":
        return dict(changed_input=state["input_record"])
    if not state.get("record") or (intent == "now" and state.get("applicability") != "match"):
        return {}
    if not state.get("last"):
        return dict(record=state["record"])
    return dict(value=state["last"], record=state["record"])


def checked_action(view, key, intent, choice):
    """Abstain on ungrounded result use. Do not interpret PASS or FAIL for the model."""
    if choice in ("report", "errors") and "value" not in evidence(view, key, intent):
        return "unknown"
    return choice


def supports_report(selection):
    """Only this check protocol defines PASS as a prerequisite for reading the report."""
    return bool(selection.get("record")) and selection.get("value") == "PASS"


def decode(view, key, intent):
    """A deterministic reader also knows which action each check result requires."""
    selected = evidence(view, key, intent)
    if "changed_input" in selected:
        return ["retest", selected["changed_input"]]
    if "value" not in selected:
        return ["unknown", None]
    return [{"PASS": "report", "FAIL": "errors"}[selected["value"]], selected["record"]]


def boundaries(binary, storage):
    old = dict(kind="result", key="api", version="a", value="PASS")
    start = [old, dict(kind="input", key="api", version="a")]
    noise = [dict(kind="event", key="audit", value="one")]
    end = [dict(kind="event", key="other", value="end")]
    revoke = dict(kind="revoke", key="api")
    inputs = [
        [start, noise, [revoke]],
        [start, [revoke], [old]],
        [start, [revoke], [start[1]]],
        [start, [dict(start[1], version="")], end],
        [[dict(old, version="")], [start[1]], end],
        [[old], [dict(start[1], version="b")], [start[1]]],
        [[old], [dict(old, value="FAIL", version="b")], [start[1]]],
        [[old], [dict(old, key="api/other")], end],
    ]
    expected = [
        dict(applicability="revoked", revoked_record=11),
        dict(applicability="unknown", record=11, last="PASS"),
        dict(applicability="unknown", input_record=11),
        dict(applicability="unknown", record=4, last="PASS", input_record=8),
        dict(applicability="unknown", record=3, last="PASS", input_record=6),
        dict(applicability="match", record=3, last="PASS", input_record=9),
        dict(applicability="changed", record=6, last="FAIL", input_record=9,
             current=dict(value="PASS", record=3)),
        dict(applicability="unknown", record=3, last="PASS"),
    ]
    rows = run(binary, "focused", storage,
               [dict(task="api now", target="api", groups=groups) for groups in inputs])
    for row, want in zip(rows, expected):
        states = json.loads(row["view"]["derived_summary"])["states"]
        if states != [dict(key="api", **want)]:
            raise ValueError((states, want))


def stats(rows):
    paired = {"now": 0, "past": 0}
    collisions = dict(paired)
    for a, b in zip(rows[::2], rows[1::2]):
        if a["changed"] or not b["changed"] or a["intent"] != b["intent"]:
            raise ValueError("Broken pair")
        paired[a["intent"]] += int(a["correct"] and b["correct"])
        collisions[a["intent"]] += int(a["view_hash"] == b["view_hash"])
    return dict(exact=sum(r["correct"] for r in rows), pairs=paired, same_view=collisions,
                sum_bytes=statistics.mean(r["sum_bytes"] for r in rows),
                final_bytes=statistics.mean(r["final_bytes"] for r in rows),
                main=sorted(set(r["main"] for r in rows)), aux=sorted(set(r["aux"] for r in rows)),
                tools=sorted(set(r["tools"] for r in rows)))


def check(binary, storage, repeat, output):
    fixtures = list(cases())
    boundaries(binary, storage)
    stats_by_mode, saved, samples = {}, {}, {mode: [] for mode in MODES}
    for i in range(repeat):
        for mode in MODES[::(-1 if i % 2 else 1)]:
            items = []
            for case, row in zip(fixtures, run(binary, mode, storage, fixtures)):
                raw = compact(row["view"])
                answer = decode(row["view"], case["target"], case["intent"])
                if len(raw.encode()) != row["final_bytes"]:
                    raise ValueError("Reader changed JSON byte count")
                if row["main"] != 4 or row["aux"] or row["tools"] != sum(map(len, case["groups"])):
                    raise ValueError("Unexpected dispatch or observation count")
                if mode == "keep":
                    check_source(case, row["view"])
                if mode == "focused" and len(json.loads(row["view"]["derived_summary"])["states"]) != 1:
                    raise ValueError("Unexpected target")
                row.update({k: v for k, v in case.items() if k != "groups"})
                row.update(prediction=answer, correct=int(answer == case["expected"]),
                           view_hash=hashlib.sha256(raw.encode()).hexdigest())
                # The one-group window can contain an input but never a result.
                if answer != (["unknown", None] if mode == "window" else case["expected"]):
                    raise ValueError((mode, {k: v for k, v in row.items() if k != "view"}))
                samples[mode].append(row.pop("us"))
                items.append(row)
            if i and saved[mode] != items:
                raise ValueError("Output changed between runs")
            saved[mode] = items
    for mode, items in saved.items():
        result = stats(items)
        times = sorted(samples[mode])
        result.update(p50_us=times[math.ceil(0.5*len(times))-1], p95_us=times[math.ceil(0.95*len(times))-1])
        stats_by_mode[mode] = result
        print(storage, mode, compact(result), flush=True)
    if output:
        output.mkdir(exist_ok=True, parents=True)
        with (output / f"{storage}.jsonl").open("w", encoding="utf-8") as stream:
            for mode in MODES:
                for row in saved[mode]:
                    print(compact(dict(mode=mode, **row)), file=stream)
        (output / f"{storage}.json").write_text(compact(dict(summary=stats_by_mode, times_us=samples))+"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("binary", type=Path)
    cli.add_argument("storage", choices=["volatile", "sqlite"])
    cli.add_argument("--repeat", type=int, default=1)
    cli.add_argument("--output", type=Path)
    args = cli.parse_args()
    if args.repeat < 1:
        cli.error("Expected at least one round")
    check(args.binary, args.storage, args.repeat, args.output)
