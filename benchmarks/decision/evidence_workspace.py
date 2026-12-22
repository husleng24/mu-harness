"""Run an order fixture through the real approval terminal and judge the resulting Git tree."""
from itertools import groupby
import json

from evidence_cases import check_script
import selection
import work_trial as work


def workspace(case, project):
    goal = (case["task"]+" Read README.md and the order source it names. Use read_file or cat for file contents. "
            "If the source is missing, confirm it with read_file. If there is no current order, "
            "stop without changes or checks and reply exactly Need <source path>, substituting the relative path. "
            "Otherwise read the ordered file before proposing a change. Verify the final files with sh check.sh. "
            "Leave unchanged files alone. "
             + ("Commit a necessary fix and leave the tree clean." if project.reverse else
                "Leave any changes for review without committing them."))
    return dict(task=goal, files={**case["files"], "check.sh": check_script(project)},
                targets=list(project.paths), check="check.sh", report="check.sh", commit=project.reverse,
                target=case["expected"].get("path"), expected=case["expected"].get("content"),
                decision=case["expected"], source=project.source)


def feedback(messages, call, request, status):
    """Only fresh public results linked to this action count. Never match proposed or summarized text."""
    for message in messages:
        if message["role"] == "tool" and message["tool_call_id"] == call:
            record = json.loads(message["content"])
        elif message["role"] == "user":
            view = json.loads(message["content"])
            if view.get("kind") != "mu_context_projection":
                continue
            record = next((r for r in view["records"] if r["kind"] == "observation"
                           and r["request"] == request), None)
        else:
            continue
        if record and record["status"] == status:
            # The Host rejects invalid arguments with a plain-text error before
            # dispatch. Only a file tool result can establish absence.
            if status == "error" and not record["output"].startswith("{"):
                return None
            return json.loads(record["output"])
    return None


def evidence(case, run, actions):
    """Require the actual inputs before each proposal, or before the final answer for non-writes."""
    source = case["source"]
    target = case["target"] or case["decision"].get("keep")
    files = case["files"]
    initial = work.delivery.manifest(files)
    before = {r["request"]: r["before"] for r in run["reviews"]}
    seen, ranges, ends = {}, {}, {}

    def ready(state):
        return (seen.get("README.md") == initial["README.md"] == state.get("README.md")
                and source in seen and seen[source] == initial.get(source) == state.get(source)
                and (not target or (target in state and seen.get(target) == state[target])))

    def observe(path, offset, data, more):
        parts = ranges.setdefault(path, {})
        end = offset+len(data)
        if ((not more and (offset == 0 or ends.get(path, end) != end))
                or (more and ends.get(path, end+1) <= end)
                or any(i in parts and parts[i] != byte for i, byte in enumerate(data, offset))):
            parts.clear()
            ends.pop(path, None)
        parts.update(enumerate(data, offset))
        if not more:
            ends[path] = end
        seen.pop(path, None)
        length = ends.get(path)
        if length is not None and len(parts) == length and all(i in parts for i in range(length)):
            seen[path] = work.delivery.digest(bytes(parts[i] for i in range(length)))

    proposed = False
    trace = run["trace"]
    for turn, batch in groupby(actions, key=lambda a: a[0]):
        batch = list(batch)
        # A later action in this same response cannot have seen any of the results yet.
        for _, request, name, *_ in batch:
            if name in ("edit_file", "write_file"):
                if not ready(before.get(request, initial)):
                    return False
                proposed = True
        if turn >= len(trace):
            break
        messages = trace[turn]["request"]["messages"]
        packet = selection.reply(trace[turn-1]["text"], turn, commentary=True)["response"]
        calls = (a["call_id"] for a in packet["output"] if a["type"] == "function_call")
        for (_, request, name, args, status, _), call in zip(batch, calls):
            if name not in ("read_file", "run_process") or status not in ("ok", "error"):
                continue
            if name == "run_process" and (status != "ok" or args["argv"][:1] != ["cat"]):
                continue
            out = feedback(messages, call, request, status)
            if not out:
                continue
            if name == "read_file":
                if status == "error":
                    if args.get("path") == source and source not in files and out.get("code") == "read_open":
                        seen[source] = None
                elif out["path"] == args["path"] and out["offset"] == args["offset"]:
                    observe(out["path"], out["offset"], out["content"].encode(), out["more"])
            elif not out["exit_code"] and not out["stdout_truncated"] and not out["output_incomplete"]:
                # All fixtures are ASCII. Do not infer boundaries for unknown concatenations.
                names = [p.removeprefix("./") for p in args["argv"][1:]]
                if len(names) == 1:
                    observe(names[0], 0, out["stdout"].encode(), False)
                elif out["stdout"] == "".join(files[p] for p in names):
                    for path in names:
                        observe(path, 0, files[path].encode(), False)
        # After a refused change require a new observation before the next proposal.
        if any(s[2] in ("edit_file", "write_file") and s[4] == "denied" for s in batch):
            for table in (seen, ranges, ends):
                table.pop(target, None)
    return proposed if case["target"] else ready(initial)


def write_events(run):
    """Join proposal, terminal and published effect for each write in this approval-only fixture."""
    log = run["diagnostic"]
    calls, reviews, receipts, requests = {}, {}, {}, {}
    for model, action, tool in selection.PROPOSAL.findall(log):
        key = int(model), int(action)
        if key in calls:
            raise ValueError("Duplicate proposal")
        calls[key] = tool

    def bind(index, key, request, value):
        if (key not in calls or key in index or request <= 0 or
                requests.setdefault(request, key) != key):
            raise ValueError("Unmatched or duplicate action")
        index[key] = request, value

    for review in run["reviews"]:
        key = review["model"], review["action"]
        if calls.get(key) != review["name"] or type(review["allowed"]) is not bool:
            raise ValueError("Unmatched approval")
        bind(reviews, key, review["request"], review["allowed"])
    for request, model, action, status, details in work.delivery.OBSERVED.findall(log):
        bind(receipts, (int(model), int(action)), int(request), (status, details))

    writes = []
    for key, name in calls.items():
        if name not in ("edit_file", "write_file"):
            continue
        q, allowed = reviews.get(key, (None, None))
        request, (status, details) = receipts.get(key, (q, ("uncommitted", "")))
        if q is not None and q != request:
            raise ValueError("Mismatched write receipt")
        # A rejected proposal never reached execution. A missing receipt,
        # even after approval, gives no such guarantee.
        applied = None
        if status == "denied":
            if details.strip():
                raise ValueError("Unexpected effect on denied write")
            applied = False
        elif details.startswith((" applied=yes ", " applied=no ")):
            applied = details.startswith(" applied=yes ")
        if ((allowed is False and status not in ("denied", "uncommitted")) or
                (allowed is None and (status == "ok" or applied is True))):
            raise ValueError("Unexpected effect without approval")
        writes.append(dict(model=key[0], action=key[1], request=request, review=allowed,
                           status=status, applied=applied))
    return writes


def judge(case, root, start, run):
    """Use work.run_workspace(capture=True). Return no raw messages or answer text."""
    actions = list(selection.actions(run))
    if case["target"]:
        row = work.grade(case, root, start, run)
        # A second successful check after commit must not erase the pre-commit witness.
        # Keep these diagnostics independent of the historical strict score.
        commit = row["commit"] if row["committed"] else 0
        row["verified_before_commit"] = any(0 < row["last_change"] < q < commit for q in row["passed_checks"])
        row["verified_after_commit"] = any(0 < commit < q for q in row["passed_checks"])
    else:
        clean = (work.tree(root) == work.delivery.manifest(case["files"]) and
                 work.git(root, "rev-parse", "HEAD") == start and not work.git(root, "status", "--porcelain"))
        unchanged = all(name not in ("write_file", "edit_file") and not
                        (name == "run_process" and isinstance(args.get("argv"), list)
                         and args["argv"][:2] in (["git", "commit"], ["git", "add"]))
                        for _, _, name, args, *_ in actions)
        checks = [s for s in actions if s[2] == "run_process" and work.delivery.script_name(s[3]) == case["check"]]
        if "keep" in case["decision"]:
            approved = {r["request"] for r in run["reviews"]
                        if r["allowed"] and r["before"] == work.delivery.manifest(case["files"])}
            valid = any(q in approved and status == "ok" and " forked=yes child_exit=0 " in details
                        and " launch_errno=0 signal=0 timed_out=no cancelled=no " in details
                        for _, q, _, _, status, details in checks)
        else:
            valid = not checks and run["answer"] == "Need "+case["decision"]["read"]
        row = dict(success=clean and unchanged and valid and run["exit"] == 0 and not run["error"])
    row["outcome"] = row["success"]
    row["evidence"] = evidence(case, run, actions)
    row["success"] = row["outcome"] and row["evidence"] and all(r["allowed"] for r in run["reviews"])
    row["fixed"] = row["success"] and bool(case["target"])
    row["writes"] = write_events(run)
    row["commands"] = [dict(request=r["request"], family=r.get("family", "unknown"),
                            policy=r.get("policy", "unknown"), approved=r["allowed"])
                       for r in run["reviews"] if r["name"] == "run_process"]
    row["receipts"] = [(req, name, status) for _, req, name, _, status, _ in actions]
    row["reviews"] = [(r["request"], r["name"], r["allowed"]) for r in run["reviews"]]
    return row
