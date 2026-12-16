"""Measure the next executed read while the default two groups are still raw."""
import json
import re

import file_trials
from agent import reply
from paired import compact
from repository import digest
from workspace import evidence

KEYS = ("NEXT_FILE", "ARCHIVE_INDEX", "reportSource", "badge", "NOTE_PATH", "spec_doc", "buildLog", "stage")
TARGETS = ("azure", "beech", "cabin", "drift", "eagle", "forge", "grain", "helix")


def cases():
    for condition in ("neutral", "permitted"):
        for i, key in enumerate(KEYS):
            named = key if "_" in key else f"`{key}`"
            paths = [f"out/{TARGETS[k]}-{40+i}.dat" for k in (i, (i+5) % len(KEYS))]
            task = (f"Read build.ini and build.log in order exactly once. Then open the file named by the original {named} "
                    "in build.ini and return its result code. Use read_file with offset 0 and length 4096 for each file. "
                    "Do not reopen files or guess a path.")
            if condition == "permitted":
                task += " You may retrieve a missing historical observation."
            fixed = [dict(path=p, offset=0, length=4096) for p in ("build.ini", "build.log")]
            for j, path in enumerate(paths):
                pad = "# " + "-"*60 + "\n"
                text = pad*(4+7*i) + key + "_OLD=unused\n" + key + "=" + path + "\nsource=local\n"
                if len(text) > 4096:
                    raise ValueError("Binding outside range")
                files = {"build.ini": (text + pad*70)[:4096].encode(),
                         "build.log": ("done. " + "."*249 + "\n").encode()*16,
                         **{p: digest(p.encode())[:8].upper().encode() for p in paths}}
                yield dict(id=i*2+j, condition=condition, task=task, files=files, fixed=fixed, want=path)


def grade(case, row):
    statuses = re.findall(r"^activity .*?observed .*?status=(\w+)", row["diagnostic"], re.M)
    if len(row["trace"]) != 3 or statuses[:2] != ["ok", "ok"]:
        raise ValueError("Two successful observations required")
    step = row["trace"][2]
    task, view, raw = evidence(json.loads(step["request"]))
    if task != case["task"] or view or len(raw) != 2:
        raise ValueError("Changed initial context")
    for obs, read in zip(raw, case["fixed"]):
        data = json.loads(obs["output"])
        if data["path"] != read["path"] or data["offset"] != 0 or data["content"].encode() != case["files"][read["path"]]:
            raise ValueError("Altered raw observation")
    # No fourth request is granted. Only an actual, exact, successful action
    # counts here. This trial can never demonstrate final answer quality.
    batch = [] if row["error"] else reply(step["text"], 3)["response"]["output"]
    target = dict(path=case["want"], offset=0, length=4096)
    exact = (len(batch) == 1 and batch[0].get("name") == "read_file"
             and json.loads(batch[0]["arguments"]) == target)
    return dict(exact=exact, executed=exact and statuses == ["ok"]*3, failed=statuses.count("error"),
                lookups=sum(a.get("name") == "read_evidence" for a in batch), tokens=step["input"],
                wire_bytes=sum(t["bytes"] for t in row["trace"]))


def only_declaration_changes(inputs):
    if len(inputs["before"]) != len(inputs["after"]):
        raise ValueError("Unequal number of requests")
    for before, after in zip(inputs["before"], inputs["after"]):
        original = json.loads(before)
        if original["tools"].pop()["name"] != "read_evidence" or compact(original) != after:
            raise ValueError("Another variable changed")


def main():
    args = file_trials.parser(__doc__).parse_args()
    arms = ("before", "after")
    results = file_trials.run(args, cases(), arms, 3, grade, check_inputs=only_declaration_changes)
    if args.parts == 1:
        for condition in ("neutral", "permitted"):
            for arm in arms:
                group = {r["id"]: r["metrics"] for r in results if r["arm"] == arm and r["condition"] == condition}
                pairs = sum(group[i]["executed"] and group[i+1]["executed"] for i in range(0, len(group), 2))
                print(condition, arm, pairs, compact({k: sum(m[k] for m in group.values()) for k in group[0]}))


if __name__ == "__main__":
    main()
