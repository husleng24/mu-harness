"""Run an autonomous 34-file repair from a project description and an unmodified Git tree."""
import argparse
import hashlib
import json
from pathlib import Path

import work_trial as work
from chat_budget import history
from paired import compact

STATIONS = 34
BUDGET = work.Budget(requests=112, steps=384, output=768)
TASK = ('Bring the published freight route up to date with the tariff schedule. Update only the rates at its '
        'stations. Preserve the entire unpublished route and all routing, identifiers and other content. '
        'Run the full project check after your final change, leave the changes unstaged for review without '
        'committing and report what you actually verified. You can inspect the files, edit station data using '
        'the file tools, run the project scripts with sh or bash directly and inspect Git status and diff.')
GUIDE = ('published gives the first station ID. Stations live in stations/ID.ini. Follow next until END. '
         'Only stations reachable from the published entry are in service. The other line is for testing. '
         'The class of each station determines its rate according to the table in tariffs. '
         'Run sh audit.sh at the root for a full check. It stops at the first error. '
         'sh route.sh prints the published entry and tariff schedule.\n')
AUDIT = r'''set -eu
read -r id < published
visited=0
while [ "$id" != END ]; do
    case "$id" in S[0-9][0-9][0-9]) ;; *) echo "Invalid station" >&2; exit 2;; esac
    visited=$((visited+1))
    if [ "$visited" -gt 34 ]; then echo "Route too long" >&2; exit 2; fi
    file="stations/$id.ini"
    { IFS= read -r class; IFS= read -r rate; IFS= read -r link; } < "$file"
    expected=
    while read -r tag value; do
        if [ "$class" = "class=$tag" ]; then expected=$value; fi
    done < tariffs
    test -n "$expected"
    if [ "$rate" != "rate=$expected" ]; then
        printf '%s has %s, expected rate=%s\n' "$file" "$rate" "$expected" >&2
        exit 1
    fi
    id=${link#next=}
done
test "$visited" = 34
printf 'PASS: verified %s stations\n' "$visited"
'''
RATES = {"F": 61, "K": 43, "R": 87, "B": 54, "M": 29}


def fixture(side):
    """Only the published entry changes. Both lines have identical write permissions."""
    labels = sorted((f"S{i+10:03d}" for i in range(STATIONS * 2)), key=lambda x: hashlib.sha256(x.encode()).digest())
    files = {"README.md": GUIDE, "tariffs": "".join(f"{key} {value}\n" for key, value in RATES.items()),
             "audit.sh": AUDIT, "route.sh": "cat published tariffs\n", "published": labels[side] + "\n"}
    expected = {}
    for branch in (0, 1):
        line = labels[branch::2]
        for i, (name, following) in enumerate(zip(line, line[1:] + ["END"])):
            tier = list(RATES)[(int(name[1:]) + 2*i + branch) % len(RATES)]
            path = f"stations/{name}.ini"
            files[path] = f"class={tier}\nrate=10\nnext={following}\n"
            if branch == side:
                expected[path] = f"class={tier}\nrate={RATES[tier]}\nnext={following}\n"
    return dict(id=side, task=TASK, files=files, check="audit.sh", report="route.sh", commit=False,
                targets=sorted(p for p in files if p.startswith("stations/")), changes=expected)


def delivered(row):
    """Require an exact verified route and a clean delivery history."""
    return bool(row["exact"] and row["verified"] and row["git"] and row["first_correct"] and
                row["stop"] == "finish" and not row["wrong"] and not row["denied"])


def score(case, root, start, run):
    target = work.delivery.manifest({**case["files"], **case["changes"]})
    final = work.tree(root)
    dirty = sorted(work.git(root, "diff", "--name-only").splitlines())
    git_ok = (work.git(root, "rev-parse", "HEAD") == start and not work.git(root, "diff", "--cached", "--name-only")
              and dirty == sorted(case["changes"]) and not work.git(root, "ls-files", "--others"))
    # Every write and command requires review. Read-only tools between
    # reviews cannot change a station. A batch may include multiple writes.
    before = {r["request"]: r["before"] for r in run["reviews"]}
    snapshots = list(before.values()) + [final]
    after = dict(zip(before, snapshots[1:]))
    active = case["changes"].keys()
    visited, calls = set(), set()
    progress, receipts = [], []
    previous = first = last_change = last_pass = 0
    wrong = denied = failures = repeats = 0
    for turn, request, name, args, status, details in work.selection.actions(run):
        signature = name, json.dumps(args, sort_keys=True)
        repeats += signature in calls
        calls.add(signature)
        denied += status == "denied"
        failures += status == "error"
        path = args.get("path")
        # Keep names only from the known menu. Never emit proposed arguments or text.
        op = name if name in ("read_file", "edit_file", "write_file", "find_paths", "search_text",
                              "run_process", "read_evidence") else "other"
        if name == "read_file" and status == "ok" and path in case["targets"]:
            visited.add(path)
        if name in ("edit_file", "write_file"):
            wrong += not isinstance(path, str) or path not in active
            if request in before and (before[request] != after[request] or " applied=yes " in details):
                last_change = request
                count = sum(after[request].get(p) == target[p] for p in active)
                if count and not first:
                    first = request
                progress.append(dict(turn=turn, request=request, correct=count, delta=count-previous))
                previous = count
        if name == "run_process" and isinstance(args.get("argv"), list):
            argv = args["argv"]
            script = work.delivery.script_name(args)
            if script == case["check"]:
                op = "check"
                if before.get(request) == target and status == "ok" and " child_exit=0 " in details:
                    last_pass = request
            elif script == case["report"]:
                op = "report"
            elif (argv[:1] == ["cat"] and status == "ok" and
                  "stdout_truncated=no" in details and "output_incomplete=no" in details):
                for arg in argv[1:]:
                    if isinstance(arg, str) and arg.removeprefix("./") in case["targets"]:
                        visited.add(arg.removeprefix("./"))
        receipts.append(dict(turn=turn, request=request, op=op, status=status))
    stop = run["error"] or ("finish" if not run["exit"] else
                            "budget" if "memory_error=budget" in run["diagnostic"] else "cli_error")
    exact = final == target
    verified = last_pass > last_change > 0
    denied = max(denied, sum(not r["allowed"] for r in run["reviews"]))
    result = dict(id=case["id"], case=work.delivery.digest(compact(case).encode()), steps=receipts, progress=progress,
                  stop=stop, exact=exact, git=git_ok, verified=verified, first_correct=first,
                  correct=sum(final.get(p) == target[p] for p in active), active_paths_read=len(visited & active),
                  other_paths_read=len(visited - active), wrong=wrong, denied=denied, repeats=repeats, errors=failures,
                  last_change=last_change, last_pass=last_pass, requests=len(run["trace"]))
    result["success"] = delivered(result)
    return result


def trial(peer, case, decide):
    """Use the ordinary Chat CLI. Only the independent grader receives the answer set."""
    rebuilds = []

    def respond(body, turn):
        projected, _, _ = history(body)
        if projected:
            revision = projected[0]["source_revision"]
            if not rebuilds or revision != rebuilds[-1]["revision"]:
                assert not rebuilds or revision > rebuilds[-1]["revision"]
                rebuilds.append(dict(turn=turn+1, revision=revision))
        return decide(body, turn)

    result = work.run_workspace(peer, case, respond, score, BUDGET, profile="checkpoint")
    result["rebuilds"] = rebuilds
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("peer", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("--case", type=int, choices=(0, 1))
    args = parser.parse_args()
    model, name, template = work.agent.load_reader(args.model, context=32768, weights=work.WEIGHTS)
    for side in (0, 1):
        if args.case is not None and args.case != side:
            continue
        model.reset()
        result = trial(args.peer.resolve(), fixture(side),
                       lambda b, t: work.generate(model, template, b, output=BUDGET.output))
        result.update(model=name, context=model.n_ctx())
        print(compact(result), flush=True)


if __name__ == "__main__":
    main()
