"""Recompute disclosed study statistics without model access or raw conversations."""
import argparse
import json
from pathlib import Path

UNITS = 100_000_000
REGISTRY = {"bash", "read_job", "read_file", "write_file", "apply_edits", "find_paths", "search_text"}


def audit(study):
    assert study["runtime"] == "70ed6021662d4f83ae5a0d65984ee2b4fe3f1eea"
    assert (study["model"], study["effort"], study["memory"]) == ("deepseek-flash", "high", "keep")
    assert (study["requests_per_trial"], study["steps_per_trial"], study["output_cap"]) == (20, 64, 8192)
    assert study["ceiling_units"] == 10 * UNITS
    expected = [(case, sample, arm) for case in ("csv_roundtrip", "backoff_config", "release_selection")
                for sample in (1, 2) for arm in (("base", "candidate") if sample == 1 else ("candidate", "base"))]
    assert [(r["case"], r["sample"], r["arm"]) for r in study["positions"]] == expected
    totals = {arm: dict(started=0, finished=0, accepted=0, requests=0, actions=0, approvals=0,
                       input=0, output=0, hit=0, miss=0, units=0, reserved_events=0,
                       tool_errors=0, tool_denials=0, feedback_bytes=0, truncated_results=0,
                       request_bytes=0, declaration_bytes=0, elapsed_ms=0)
              for arm in ("base", "candidate")}
    rows, first = [], set()
    for row in study["positions"]:
        t = totals[row["arm"]]
        assert row["state"] in ("not_started", "started", "finished", "interrupted")
        assert (row["state"] == "finished") == ("result" in row)
        if row["state"] == "not_started":
            assert not row["events"]
        t["started"] += row["state"] != "not_started"
        assert len(row["events"]) <= 20
        units = 0
        for event in row["events"]:
            assert set(event["declared_tools"]) == ({"bash"} if row["arm"] == "candidate" else REGISTRY)
            assert len(event["declared_tools"]) == (1 if row["arm"] == "candidate" else 7)
            if event["state"] in ("metered", "metered_invalid_response"):
                for key in ("hit", "miss", "input", "output"):
                    assert type(event[key]) is int and event[key] >= 0
                assert event["hit"] + event["miss"] == event["input"]
                assert event["output"] <= 8192
                charge = 4 * event["hit"] + 200 * event["miss"] + 800 * event["output"]
                for key in ("input", "output", "hit", "miss"):
                    t[key] += event[key]
            else:
                assert event["state"] in ("attempted", "failed")
                charge = event["reserved_units"]
                t["reserved_events"] += 1
            assert event["charged_units"] == charge <= event["reserved_units"]
            assert event["request_bytes"] <= 262144
            units += charge
            t["requests"] += 1
            t["actions"] += len(event.get("tools", []))
            t["request_bytes"] += event["request_bytes"]
            t["declaration_bytes"] += event["declaration_bytes"]
        t["units"] += units
        summary = dict(case=row["case"], sample=row["sample"], arm=row["arm"], state=row["state"],
                       requests=len(row["events"]), units=units, accepted=False)
        if "result" in row:
            r = row["result"]
            h = r["host"] or {}
            verdict = (r["exit"] == 0 and r["oracle_pass"] and r["scope_preserved"] and
                       h.get("has_finish") == 1 and h.get("finish") == 0 and r["memory_error"] == "none" and
                       all(v["allowed"] for v in r["reviews"]))
            assert r["accepted"] == verdict
            assert row["state"] == "finished"
            assert r["requests"] == len(r["request_hashes"])
            if not study["stop"]:
                assert r["requests"] == len(row["events"])
            t["finished"] += 1
            t["accepted"] += verdict
            t["approvals"] += sum(v["allowed"] for v in r["reviews"])
            t["tool_errors"] += r["tool_errors"]
            t["tool_denials"] += r["tool_denials"]
            t["feedback_bytes"] += r["model_seen_feedback"]["bytes"]
            t["truncated_results"] += r["model_seen_feedback"]["truncated_results"]
            t["elapsed_ms"] += r["elapsed_ms"]
            first.add(r["first_messages_sha256"])
            summary.update(accepted=verdict, oracle=r["oracle_pass"], scope=r["scope_preserved"],
                           approvals=sum(v["allowed"] for v in r["reviews"]),
                           observations=r["observations"], errors=r["tool_errors"], denials=r["tool_denials"],
                           elapsed_ms=r["elapsed_ms"])
        rows.append(summary)
    assert sum(t["units"] for t in totals.values()) == study["charged_units"] <= study["ceiling_units"]
    assert len(first - {None}) <= 1
    return dict(stop=study["stop"], totals=totals, rows=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(json.loads(args.study.read_text())), indent=2))
