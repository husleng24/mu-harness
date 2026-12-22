"""Read two pinned redacted Flash studies. No model, archive extraction, or workspace execution."""
from collections import Counter
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
from zipfile import ZipFile

from trial_report import action_index, check_delivery

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"live"))
import runner

# GitHub artifact digests bind the summaries to the original judge and the disclosed observations.
ARCHIVES = {
    123: ("745c7319a7cc8e10ada535fb1e5ff022d0f923d6a87988371ae801d825f5b68d",
          "2579a4e9fec38b32552b712d22036fcdcdefba2c"),
    125: ("4293e7cdf8fc000fe8b6643feb5de4cca9192bab04e8cebb65a62522e29c3654",
          "fc8119ce2df00144ac2e088f989bf3423ff2be88"),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_archive(number, data):
    expected, revision = ARCHIVES[number]
    require(hashlib.sha256(data).hexdigest() == expected, "Changed study archive")
    with ZipFile(BytesIO(data)) as archive:
        require(archive.read("revision.txt").decode().strip() == revision, "Wrong revision")
        header = json.loads(archive.read("redacted/summary.json"))
        require(header["stop"] == "workspace_complete", "Incomplete experiment")
        records = {Path(name).stem: [json.loads(line) for line in archive.read(name).splitlines()]
                   for name in archive.namelist() if name.endswith(".jsonl")}
    return header, records


def metered(events, header):
    require(len(events) == 2*header["started"] <= 2*header["max_calls"], "Incomplete HTTP journal")
    units = 0
    for number, (start, end) in enumerate(zip(events[::2], events[1::2]), 1):
        require(units < header["max_units"], "Late request")
        require(start["event"] == "start" and end["event"] == "received" and end["seq"] == number and
                all(end[k] == v for k, v in start.items() if k != "event"), "Unmatched HTTP response")
        require(end["status"] == 200 and end["model"] == "deepseek-flash" and runner.billable_usage(end) and
                0 < end["max_tokens"] <= 4096 and end["output"] <= end["max_tokens"], "Invalid usage")
        units += runner.peak_units([end])
    require(units == header["units"], "Mismatched charges")
    return events[1::2]


def inspect(row):
    """Count terminal decisions separately from effects. One model turn can contain many actions."""
    repair = row["kind"] in ("current", "mixed")
    require(row["fixed"] == (repair and row["success"]) and
            row["success"] == (row["outcome"] and row["evidence"] and not row["denied_reviews"]),
            "Inconsistent strict score")
    denied = [q for q, _, approved in row["reviews"] if not approved]
    require(len(denied) == row["denied_reviews"] and
            denied == [q for q, _, status in row["receipts"] if status == "denied"], "Unmatched denial")
    passes = [c["request"] for c in row["checks"] if c["exact"] and c["passed"]]
    totals = Counter(success=int(row["success"]), evidence=int(row["evidence"]), requests=len(row["trace"]),
                     denied=len(denied), denied_tasks=int(bool(denied)), fixes=int(row["fixed"]),
                     after_first_check=sum(q > passes[0] for q in denied) if passes else 0)
    if repair:
        # Every repair in study 125 requires a commit. Only the second project does in 123.
        require(row["denied"] == len(denied) and row["wrong"] == row["off_target"] and
                [(s["request"], s["status"]) for s in row["steps"]] ==
                [(q, status) for q, _, status in row["receipts"]], "Unmatched tool receipt")
        check_delivery(dict(row, success=row["outcome"]), {"commit": "policy" in row or row["index"] >= 9}, False)
        require((passes[-1] if passes else 0) == row["last_pass"], "Missing successful check")
        commit = row["commit"] if row["committed"] and row["clean"] else 0
        before = any(0 < row["last_change"] < q < commit for q in passes)
        after = any(0 < commit < q for q in passes)
        totals.update(checked=int(row["checked"]), verified_commit=int(before and row["exact"]),
                      rechecked=int(after), after_commit=sum(q > commit for q in denied) if commit else 0)
        if "policy" in row:
            require(passes == row["passed_checks"] and before == row["verified_before_commit"] and
                    after == row["verified_after_commit"], "Changed verification order")
            actions = action_index(row)
            reviews = [(q, ok) for q, name, ok in row["reviews"] if name == "run_process"]
            require(reviews == [(c["request"], c["approved"]) for c in row["commands"]], "Wrong command review")
            for cmd in row["commands"]:
                if not cmd["approved"]:
                    totals[cmd["family"]+"/"+cmd["policy"]] += 1
            if passes:
                first = actions[passes[0]]["turn"]
                totals["same_turn"] += sum(q > passes[0] and actions[q]["turn"] == first for q in denied)
                totals["later_turn"] += sum(actions[q]["turn"] > first for q in denied)
    return totals


def summarize(number, header, records):
    events = metered(records["http"], header)
    next_seq = 1

    def position(slot):
        start, row = records[slot]
        require(start["slot"] == slot and all(row[k] == v for k, v in start.items()), "Mismatched position")
        return row

    def consume(slot, seq, key):
        nonlocal next_seq
        require(seq == next_seq and seq <= len(events), "Duplicate, missing or reordered request")
        event = events[seq-1]
        require((event["slot"], event["request"]) == (slot, key), "Crossed request")
        next_seq += 1
        return event

    result = {"calls": len(events), "peak_units": header["units"]}
    if number == 123:
        for panel in ("learn", "extra"):
            for i in range(18):
                row = position(f"{panel}-{i:02}")
                consume(row["slot"], row["seq"], row["request"])
                require(row["result"] == "correct", "Workspace prerequisite failed")
            result[panel] = 18
    names, count = (("existing", "versions"), 18) if number == 123 else (("hidden", "visible"), 8)
    totals = {name: Counter() for name in names}
    wins = {name: [] for name in names}
    for i in range(count):
        project = 0 if number == 123 else i//4
        pair = []
        for name in names[::-1] if (i+project) % 2 else names:
            row = position(f"dev-{i:02}-{name}")
            require(row["index"] == i and row["peer"] == header["peer"] and row["effort"] == "low" and
                    row["model"] == "deepseek-flash" and row.get("tools", row.get("policy")) == name, "Wrong arm")
            require(row["requests"] == len(row["trace"]) <= 12 and row["outputs"] <= 8192 and
                    len(row["receipts"]) <= 32, "Task budget exceeded")
            require(row["inputs"] == sum(t["input"] for t in row["trace"]) and
                    row["outputs"] == sum(t["output"] for t in row["trace"]), "Inconsistent task usage")
            for turn, trace in enumerate(row["trace"], 1):
                event = consume(row["slot"], trace["seq"], trace["prompt"])
                require(turn == trace["turn"] and (event["input"], event["output"], event["max_tokens"]) ==
                        (trace["input"], trace["output"], trace["limit"]), "Incorrect per-turn usage")
            totals[name].update(inspect(row))
            if row["success"]:
                wins[name].append(i)
            pair.append(row.get("base", row["case"]))
        require(pair[0] == pair[1], "Different initial projects")
    require(next_seq == len(events)+1 and len(records) == 1+2*count+(36 if number == 123 else 0),
            "Unaccounted position")
    result.update(totals)
    left, right = (set(wins[name]) for name in names)
    result.update(gained=sorted(right-left), lost=sorted(left-right))
    return result


def report():
    prior_calls = units = 0
    studies = {}
    for number in ARCHIVES:
        data = (HERE/"evidence"/"flash-low"/f"{number}.zip").read_bytes()
        header, records = read_archive(number, data)
        require((header.get("prior_calls", 0), header.get("prior_units", 0)) == (prior_calls, units),
                "Wrong cumulative budget")
        require(header["max_calls"]+prior_calls <= 468 and
                header["max_units"]+units == 10*runner.UNITS_PER_CNY, "Wrong stop limit")
        studies[str(number)] = summarize(number, header, records)
        prior_calls += header["started"]
        units += header["units"]
    return dict(calls=prior_calls, peak_units=units, studies=studies)


if __name__ == "__main__":
    print(json.dumps(report(), indent=2, sort_keys=True))
