"""Offline paired workspaces. A deterministic client consumes real Chat observations."""
import argparse
import json
from pathlib import Path
import re
import tempfile

from agent import reply
from chat_budget import history
from delivery import OBSERVED, manifest
from evidence_workspace import feedback
from paired import compact
from repository import propose
from selection import actions
from terminal import interact
from work_trial import git, initialize, tree


CHECK = "sh check.sh | grep -E '^validated$'"
COMMIT = "git commit -qm 'Refresh active summary' -- reports"
MUTATIONS = ("write_file", "apply_edits")
ARMS = ("small", "batch", "span", "rewrite", "grouped")
INVOICE = r"""set -eu
for source in ledger/*.tsv; do
    name=$(basename "$source" .tsv)
    file="reports/$(cat active)-$name.env"
    sum=$(awk '{s+=$2} END {print s}' "$source")
    count=$(wc -l < "$source" | tr -d ' ')
    grep -qx "amount=$sum" "$file"
    grep -qx "items=$count" "$file"
done
echo validated
"""
THEME = r"""set -eu
id=$(cat active)
accent=$(sed -n "s/^$id: //p" colors)
file="reports/$id.css"
grep -qx -- "--accent: $accent;" "$file"
grep -qx -- "--border: $accent;" "$file"
echo validated
"""


def fixture(project, side):
    """Only 'active' changes within a pair. Both names receive the same write permission."""
    active = ("east", "west")[side]
    files = {"active": active+"\n"}
    targets, changes = [], {}
    if project == "theme":
        files.update({"colors": "east: #115522\nwest: #112255\n", "check.sh": THEME})
        task = "Set accent and border of the active theme from colors. Keep all user rules. Commit."
        for region, color in (("east", "#115522"), ("west", "#112255")):
            path = f"reports/{region}.css"
            targets.append(path)
            files[path] = "--accent: #fff;\n/* user */\n--border: #ccc;\n--other: #fff;\n"
            if region == active:
                changes[path] = f"--accent: {color};\n/* user */\n--border: {color};\n--other: #fff;\n"
    else:
        count = 18 if project == "long" else 1
        task = (f"Update active invoices 01..{count:02d} only. Sum ledger amounts and count rows. "
                "Keep the user's notes and leave changes for review.")
        files["check.sh"] = INVOICE
        for n in range(1, count+1):
            values = [(i*7 + n) % 83 for i in range(1200+n)]
            files[f"ledger/{n:02d}.tsv"] = "".join(f"{i:06d}\t{v}\n" for i, v in enumerate(values))
            for region in ("east", "west"):
                path = f"reports/{region}-{n:02d}.env"
                targets.append(path)
                note = f"# 用户备注 {region} {n}\n"
                files[path] = note+"items=0\namount=0\n"
                if region == active:
                    changes[path] = note+f"items={len(values)}\namount={sum(values)}\n"
    task += f" Verify with {CHECK}. Only that command"
    if project == "theme":
        task += f" and {COMMIT}"
    task += " may run. Use file tools for reading and changing the reports."
    return dict(files=files, targets=targets, changes=changes, commit=project == "theme", task=task, check=CHECK)


def command(script):
    return "bash", dict(cwd=".", command=script)


def read(path, limit):
    text = ""
    offset = 0
    while True:
        page, = yield [("read_file", dict(path=path, offset=offset, length=limit))]
        assert page["path"] == path and page["offset"] == offset
        text += page["content"]
        if not page["more"]:
            return text
        offset = page["next_offset"]
        assert offset == len(text.encode())


def edits(path, original, pairs, arm):
    changes = [dict(old_text=old, new_text=new) for old, new in pairs]
    if arm in ("grouped", "small"):
        return [("apply_edits", dict(path=path, edits=changes))]
    if arm in ("span", "rewrite"):
        if arm == "span":
            left = min(original.index(old) for old, _ in pairs)
            right = max(original.index(old)+len(old) for old, _ in pairs)
            original = before = original[left:right]
        for old, new in pairs:
            assert original.count(old) == 1
            original = original.replace(old, new)
        if arm == "span":
            return [("apply_edits", dict(path=path, edits=[dict(old_text=before, new_text=original)]))]
        return [("write_file", dict(path=path, content=original, overwrite=True))]
    return [("apply_edits", dict(path=path, edits=[change])) for change in changes]


def solve(task, arm, page):
    """One stateful reader. No fixture object, filesystem, approval state or grader input."""
    if arm == "small":
        page = 4096
    active = (yield from read("active", page)).strip()
    if "theme" in task:
        text = yield from read("colors", page)
        color = dict(row.split(": ") for row in text.splitlines())[active]
        path = f"reports/{active}.css"
        old = yield from read(path, page)
        pairs = [(line, line.split(":")[0]+": "+color+";") for line in old.splitlines()
                 if line.startswith(("--accent:", "--border:"))]
        yield edits(path, old, pairs, arm)
    else:
        end = int(re.search(r"01\.\.(\d+)", task)[1])
        for i in range(1, end+1):
            data = yield from read(f"ledger/{i:02d}.tsv", page)
            rows = [int(line.split()[1]) for line in data.splitlines()]
            path = f"reports/{active}-{i:02d}.env"
            old = yield from read(path, page)
            wanted = {"items": len(rows), "amount": sum(rows)}
            pairs = [(line, f"{key}={wanted[key]}") for line in old.splitlines()
                     for key in wanted if line.startswith(key+"=")]
            yield edits(path, old, pairs, arm)
    result, = yield [command(CHECK)]
    if result.get("exit_code") != 0 or result.get("stdout") != "validated\n":
        return "Check failed"
    if "Commit." in task:
        yield [command(COMMIT)]
    return "Done"


def report_reads(case, trace, events, owners):
    """First response after which the client had received the original report, possibly in pages."""
    expected = {p: case["files"][p].encode() for p in case["changes"]}
    covered = {p: set() for p in expected}
    complete = {}
    for turn, req, name, args, status, _ in events:
        if name != "read_file" or status != "ok" or turn >= len(trace):
            continue
        path = args["path"]
        if path not in expected or path in complete:
            continue
        # A Host success or a path in a proposal alone supplies no bytes.
        # Bind the public result to the original tool call in the next request.
        packet = reply(trace[turn-1]["text"], turn, commentary=True)["response"]
        calls = [a["call_id"] for a in packet["output"] if a["type"] == "function_call"]
        call = calls[owners[req][1]-1]
        page = feedback(trace[turn]["request"]["messages"], call, req, status)
        if not page or page["path"] != path or page["offset"] != args["offset"]:
            continue
        start = page["offset"]
        data = page["content"].encode()
        end = start+len(data)
        if page["bytes"] == len(data) and data == expected[path][start:end]:
            covered[path].update(range(start, end))
            if len(covered[path]) == len(expected[path]):
                complete[path] = turn
    return complete


def grade(case, root, start, run):
    """Join user reviews to committed Host receipts, then check the independent tree and Git."""
    expected = manifest({**case["files"], **case["changes"]})
    final = tree(root)
    target = sorted(case["changes"])
    exact = final == expected
    head = git(root, "rev-parse", "HEAD")
    if case["commit"]:
        git_ok = (git(root, "rev-list", "--parents", "-n", "1", head).split() == [head, start] and
                  git(root, "diff", "--name-only", start, head).splitlines() == target and
                  not git(root, "status", "--porcelain"))
    else:
        git_ok = (head == start and git(root, "diff", "--name-only").splitlines() == target
                  and not git(root, "diff", "--cached", "--name-only") and not git(root, "ls-files", "--others"))
    reviews = {r["request"]: r for r in run["reviews"]}
    receipts = OBSERVED.findall(run["diagnostic"])
    owners = {int(q): (int(m), int(a)) for q, m, a, _, _ in receipts}
    events = list(actions(run))
    change = check = commit = 0
    read_at, edited = report_reads(case, run["trace"], events, owners), set()
    denied = errors = 0
    mismatches = len(run["reviews"]) - len(reviews) + len(receipts) - len(owners)
    read_first = True
    for turn, req, name, args, status, detail in events:
        if name in MUTATIONS:
            # A read in the same model batch cannot inform the proposal.
            path = args.get("path")
            if isinstance(path, str):
                read_first &= read_at.get(path, turn) < turn
                edited.add(path)
            else:
                read_first = False
        denied += status == "denied"
        errors += status not in ("ok", "denied")
        review = reviews.pop(req, None)
        if not review:
            # A guard can reject a stale write before the terminal prompt.
            if name != "read_file" and status != "denied":
                mismatches += 1
            continue
        if (owners.get(req) != (review["model"], review["action"]) or
                (turn, name, args) != (review["turn"], review["name"], review["args"]) or
                (status == "denied") == review["allowed"]):
            mismatches += 1
        if name in MUTATIONS:
            if status == "ok" and " applied=yes durable=yes cleanup_pending=no " in detail:
                change = req
            elif status == "ok":
                mismatches += 1
        elif (" forked=yes child_exit=0 launch_errno=0 signal=0 timed_out=no cancelled=no " in detail and
              status == "ok" and review["before"] == expected):
            if (name, args) == command(case["check"]):
                check = req
            if (name, args) == command(COMMIT):
                commit = req
    finish = not run["exit"] and not run["error"]
    verified = 0 < change < check
    delivered = git_ok and (commit > check if case["commit"] else not commit)
    read_first &= edited == set(target)
    success = exact and verified and delivered and read_first and finish and not (denied or errors or reviews or mismatches)
    return dict(success=success, exact=exact, verified=verified, delivered=delivered, finish=finish,
                read_first=read_first,
                actions=len(events), approvals=sum(r["allowed"] for r in run["reviews"]), denied=denied,
                errors=errors, unmatched=mismatches+len(reviews), requests=len(run["trace"]),
                argument_bytes=sum(len(compact(e[3]).encode()) for e in events))


def trial(peer, project, side, arm, *, veto=False, client=solve, revise=None):
    case = fixture(project, side)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        start = initialize(root, case)

        def authorize(review):
            review["before"] = tree(root)
            name, args = review["name"], review["args"]
            if name in MUTATIONS:
                return args["path"] in case["targets"]
            if (name, args) == command(case["check"]):
                return not veto and (root/"check.sh").read_bytes() == case["files"]["check.sh"].encode()
            return case["commit"] and (name, args) == command(COMMIT)

        revisions, sizes = set(), []
        routine, count = None, 0
        revised = None

        def decide(body, turn):
            nonlocal routine, count, revised
            sizes.append(len(compact(body).encode()))
            projected, raw, native = history(body)
            if projected:
                revisions.add(projected[0]["source_revision"])
            try:
                if not turn:
                    tools = {t["function"]["name"]: t["function"] for t in body["tools"]}
                    page = tools["read_file"]["parameters"]["properties"]["length"]["maximum"]
                    task = json.loads(body["messages"][1]["content"])["task"]
                    routine = client(task, arm, page)
                    batch = next(routine)
                else:
                    received = (raw+native)[-count:]
                    if len(received) != count or any(e["status"] != "ok" for e in received):
                        return dict(text="Blocked"), None
                    batch = routine.send([json.loads(e["output"]) for e in received])
                count = len(batch)
                if revise and revised is None and batch[0][0] in MUTATIONS:
                    # The client has already prepared its proposal. Only the
                    # workspace and the independently required bytes change.
                    path, = case["changes"]
                    before, after = (("/* user */", "/* new user note */") if revise == "note"
                                     else ("--border: #ccc;", "--border: #999;"))
                    revised = case["files"][path].replace(before, after)
                    (root/path).write_text(revised)
                    if revise == "note":
                        case["changes"][path] = case["changes"][path].replace(before, after)
                return dict(text="".join(propose(*action) for action in batch)), None
            except StopIteration as end:
                return dict(text=end.value), None

        args = [str(peer), "run", "--model", "local", "--provider", "deepseek", "--workspace", str(root),
                "--allow-read", "--allow-write", "--allow-exec", "--activity",
                "--max-tokens", "1024", "--reasoning-effort", "low", "--requests", "128", "--steps", "384",
                "--command-timeout-ms", "5000", "--memory", "checkpoint", "--memory-trigger-groups", "8",
                "--memory-keep-groups", "2"]
        run = interact(args+["--", case["task"]], decide, authorize, capture=True, chat=True)
        row = grade(case, root, start, run)
        if revise:
            path, = case["changes"]
            row.update(revision=revise, intact=bool(revised and tree(root) == manifest({**case["files"], path: revised})))
        return dict(project=project, side=side, arm=arm, **row, rebuilds=len(revisions), request_bytes=sum(sizes))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("peer", type=Path)
    parser.add_argument("--arms", nargs="+", choices=ARMS, default=ARMS)
    parser.add_argument("--drift", action="store_true", help="exercise changed user notes and conflicting originals")
    args = parser.parse_args()
    failed = False
    cases = ([("theme", "note"), ("theme", "conflict")] if args.drift else
             [("invoice", None), ("theme", None), ("long", None)])
    for project, change in cases:
        for side in (0, 1):
            for arm in args.arms:
                result = trial(args.peer.resolve(), project, side, arm, revise=change)
                print(compact(result), flush=True)
                if not change or (arm == "grouped" and change == "note"):
                    failed |= not result["success"]
                elif arm == "grouped":
                    failed |= not result["intact"] or result["success"]
    if failed:
        raise SystemExit("Unsuccessful workspace. Keep all attempted positions.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    main()
