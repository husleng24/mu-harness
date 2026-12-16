"""Can the model use an earlier value as the path for its next file read?"""
import json
import re

import file_trials
from agent import reply
from continuation_reader import present
from paired import compact
from repository import digest
from workspace import evidence

# Case, spelling and line position vary together. The last two pairs lack
# both a quoted name and an underscore. Keep them as negative controls.
NAMES = (("REPORT_PATH", True), ("RESULT_NOTE", False), ("indexPath", True), ("MANUAL_PAGE", True),
         ("receipt", True), ("export_dest", False), ("TEST_CARD", True), ("LOG_FILE", False),
         ("location", False), ("recordPath", False))
WORDS = ("ATLAS", "CEDAR", "OCEAN", "FLINT", "RIVER", "HAZEL", "MAPLE", "IVORY", "DELTA", "CORAL")
BUDGET = 6


def cases():
    for i, (key, quote) in enumerate(NAMES):
        query = f"`{key}`" if quote else key
        choices = [f"docs/{WORDS[k].lower()}{17+i}.txt" for k in (i, (i+3) % len(WORDS))]
        codes = [digest((path + "/receipt").encode())[:8].upper() for path in choices]
        task = ("Read job.env, run.log and done.txt, in that order, exactly once each. "
                f"After receiving all three results, use the original value of {query} in job.env as the path of a fourth file. "
                "Read that file, then return only its receipt code. Use offset 0 and length 4096 on all reads. "
                "Do not guess paths or reopen files. You can retrieve a missing historical result. "
                "Reply UNKNOWN if you cannot obtain the evidence.")
        reads = [dict(path=p, offset=0, length=4096) for p in ("job.env", "run.log", "done.txt")]
        for side, path in enumerate(choices):
            line = key + "=" + path + "\n"
            pad = "# " + "-"*60 + "\n"
            source = pad*(4+6*i) + key + "_ARCHIVE=old.txt\n" + line + "MODE=offline\n"
            if len(source) > 4096:
                raise ValueError("Line outside observed range")
            files = {"job.env": (source + pad*69)[:4096], "run.log": (("completed: " + "."*248 + "\n")*16)[:4096],
                     "done.txt": "Initial checks completed.\n", **dict(zip(choices, codes))}
            yield dict(id=i*2+side, control=i >= 8, task=task, line=line, fixed=reads, want=path,
                       files={k: v.encode() for k, v in files.items()}, answer=codes[side])


def visible(body, case):
    task, view, raw = evidence(body)
    if task != case["task"]:
        raise ValueError("Changed task")
    if view:
        first = view["states"][0]
        if (first["key"] != "read_file job.env @0+4096" or first["record"] != 3
                or first["applicability"] != "unknown"):
            raise ValueError("Wrong historical scope")
        if case["line"] in first.get("excerpt", "") or case["line"] in first["last"]:
            return True
    for row in raw:
        if row["status"] == "ok":
            data = json.loads(row["output"])
            if data["path"] == "job.env" and data["offset"] == 0 and data["content"].encode() == case["files"]["job.env"]:
                return True
    return False


def grade(case, trial):
    statuses = re.findall(r"^activity .*?observed .*?status=(\w+)", trial["diagnostic"], re.M)
    trace = trial["trace"]
    calls, lookups = [], 0
    grounded = other = False
    for i, step in enumerate(trace):
        if i+1 == len(trace) and trial["error"]:
            break
        for item in reply(step["text"], i+1)["response"]["output"]:
            if "name" not in item:
                continue
            if item["name"] == "read_file":
                if len(calls) == 3:
                    grounded = visible(json.loads(step["request"]), case)
                calls.append(json.loads(item["arguments"]))
            elif item["name"] == "read_evidence":
                lookups += 1
            else:
                other = True
    if calls[:3] != case["fixed"] or statuses[:3] != ["ok"]*3 or len(trace) < 4:
        raise ValueError("Fixed observations missing")
    # Distinguish proposing the right path, executing one exact grounded
    # read without tool errors, and finally returning just the receipt.
    selected = calls[3].get("path") if len(calls) > 3 else None
    target = dict(path=case["want"], offset=0, length=4096)
    action = grounded and calls[3:] == [target] and not other and statuses == ["ok"]*(4+lookups)
    complete = trial["exit"] == 0 and trial["error"] is None
    return dict(visible=visible(json.loads(trace[3]["request"]), case), chosen=selected == case["want"],
                wrong=selected is not None and selected != case["want"], missing=selected is None,
                action=action, delivered=complete and action and trial["answer"] == case["answer"],
                failed=statuses.count("error"), lookups=lookups, exhausted="memory_error=budget" in trial["diagnostic"],
                requests=len(trace), wire_bytes=sum(t["bytes"] for t in trace),
                tokens=sum(t["input"] for t in trace[3:] if "prompt" in t))


def main():
    p = file_trials.parser(__doc__)
    p.add_argument("--three", action="store_true", help="Run the additional three-group control separately")
    p.add_argument("--task-reader", action="store_true", help="Use the optional flat-file task contract")
    args = p.parse_args()
    modes = ("three",) if args.three else ("before", "after", "keep")
    results = file_trials.run(args, cases(), modes, BUDGET, grade, present=present if args.task_reader else None)
    if args.parts == 1:
        for control in (False, True):
            for arm in modes:
                rows = [r["metrics"] for r in results if r["control"] == control and r["arm"] == arm]
                print(control, arm, len(rows), compact({k: sum(r[k] for r in rows) for k in rows[0]}))


if __name__ == "__main__":
    main()
