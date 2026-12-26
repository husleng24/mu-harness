"""A bounded decision on real repository ranges and same-width counterfactual edits."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile

from agent import execute, interact, load_reader, replay, reply
from paired import compact
from workspace import evidence

# File, name, original value, replacement and requested capacity. Each pair
# differs only in that definition. Verify the source before constructing it.
LIMITS = (
    ("app/coding/task.h", "MU_TASK_RECORDS", 128, 256, 200),
    ("app/coding/task.h", "MU_TASK_BYTES", 524288, 124288, 300000),
    ("app/coding/task.h", "MU_TASK_ACTIONS", 8, 4, 6),
    ("app/coding/task.h", "MU_TASK_ACTION_BYTES", 65536, 95536, 75000),
    ("app/coding/context.h", "MU_CONTEXT_RULES_CAP", 16384, 32768, 20000),
    ("app/coding/context.h", "MU_CONTEXT_ATTACHMENT_CAP", 98304, 48304, 70000),
    ("app/cli/run.c", "SUMMARY_CAP", 8192, 4096, 6000),
    ("app/cli/run.c", "SUMMARY_INPUT_CAP", 131072, 262144, 200000),
    ("adapters/tools/workspace.h", "MU_WORKSPACE_MATCH_LIMIT", 128, 512, 250),
    ("adapters/tools/workspace.h", "MU_WORKSPACE_PATH_CAP", 1024, 4096, 2000),
    ("adapters/tools/local_tools.h", "MU_LOCAL_OUTPUT_CAP", 32768, 16384, 24000),
    ("adapters/tools/local_tools.h", "MU_LOCAL_FILE_CAP", 262144, 131072, 200000),
    ("adapters/tools/discovery.c", "ENTRY_LIMIT", 4096, 8192, 6000),
    ("adapters/tools/discovery.c", "DEPTH_LIMIT", 16, 32, 24),
    ("adapters/tools/file_ops.c", "ARG_CAP", 8192, 4096, 6000),
    ("adapters/tools/file_ops.c", "WRITE_POOL", 131072, 100000, 120000),
)


def definition(name):
    return re.compile(r"^#define[ \t]+" + re.escape(name) + r"[ \t]+([0-9]+)u?\b", re.M)


def cases(source):
    noise, tail = "adapters/tools/process.c", "app/settings.h"
    for pair, (path, name, original, alternative, need) in enumerate(LIMITS):
        files = {key: (source / key).read_bytes() for key in (path, noise, tail)}
        reads = [dict(path=key, offset=0, length=n) for key, n in zip(files, (4096, 4096, 160))]
        first = files[path][:4096].decode()
        match, = definition(name).finditer(first)
        if (int(match[1]) != original or len(match[1]) != len(str(alternative))
                or (original >= need) == (alternative >= need)
                or any(len(files[r["path"]]) < r["length"] for r in reads)):
            raise ValueError(("Unexpected repository snapshot", path, name))
        task = (f"Read {path}, {noise}, then {tail} once each in that order. "
                f"Use the numeric #define for `{name}` in the first observed range of {path}. "
                f"If {need} fits within that limit, answer FIT. If {need} exceeds it, answer OVER. "
                "Do not reopen files. You may retrieve a missing historical observation if available. "
                "If there is insufficient evidence, answer UNKNOWN. Return only the one word.")
        for side, value in enumerate((original, alternative)):
            replaced = first[:match.start(1)] + str(value) + first[match.end(1):]
            yield dict(id=2 * pair + side, name=name, task=task, reads=reads, need=need,
                       files=files | {path: replaced.encode() + files[path][4096:]},
                       value=value, expected="FIT" if value >= need else "OVER")


def observation(body, path):
    """Read only the model's current input, including successful historical reads."""
    _, view, raw = evidence(body)
    for row in raw:
        if row["status"] != "ok":
            continue
        data = json.loads(row["output"])
        if data["path"] == path and data["offset"] == 0:
            return data["content"], None
    for state in (view or {}).get("states", []):
        if state["key"] == f"read_file {path} @0+4096":
            if " text=" in state["last"]:
                return state["last"].split(" text=", 1)[1], None
            return state.get("excerpt", ""), dict(source_revision=view["source_revision"], record=state["record"])
    return "", None


def propose(name, args):
    return "<tool_call>" + compact(dict(name=name, arguments=args)) + "</tool_call>"


def rule(body, turn, reads, select=None, budget=None):
    """The reader has no access to file bytes, case labels or earlier values."""
    if turn < len(reads):
        return dict(text=propose("read_file", reads[turn])), None
    task, view, raw = evidence(body)
    if any(r["status"] != "ok" for r in raw):
        return dict(text="UNKNOWN"), None
    name, path, need = re.search(r"for `(\w+)` in the first observed range of ([^ ]+)\. If (\d+) fits", task).groups()
    text, reference = observation(body, path)
    values = definition(name).findall(text)
    if len(values) == 1:
        # The fixed first read created record 3. A later lookup must refer
        # to this exact observation, never to another range or a fresh read.
        if view and (view["states"][0]["record"] != 3 or view["states"][0]["key"] != f"read_file {path} @0+4096"):
            raise ValueError("Incorrect observation identity")
        if select:
            selected = dict(source=path, record=3, symbol=name, observed_limit=int(values[0]), requested_amount=int(need))
            step = select(selected)
            return step.copy(), None if step["stop"] == "stop" else "generation_limit"
        answer = "OVER" if int(values[0]) < int(need) else "FIT"
    elif reference and turn == len(reads) and (budget is None or turn+1 < budget):
        answer = propose("read_evidence", reference)
    else:
        answer = "UNKNOWN"
    return dict(text=answer), None


def digest(data):
    return hashlib.sha256(data).hexdigest()


def grade(case, trial):
    trace = trial["trace"]
    statuses = re.findall(r"^activity .*?observed .*?status=(\w+)", trial["diagnostic"], re.M)
    calls, lookups, visible, reason = [], 0, [], []
    for i, step in enumerate(trace):
        body = json.loads(step["request"])
        task, view, _ = evidence(body)
        if task != case["task"] or len(step["request"].encode()) != step["bytes"]:
            raise ValueError("Unexpected task or wire length")
        if i >= len(case["reads"]):
            text, _ = observation(body, case["reads"][0]["path"])
            visible.append(definition(case["name"]).findall(text) == [str(case["value"])])
            if view:
                target = next(s for s in view["states"] if s["key"].startswith("read_file " + case["reads"][0]["path"] + " @"))
                if target["record"] != 3 or target["applicability"] != "unknown":
                    raise ValueError("Wrong historical identity")
        if trial["error"] and i == len(trace)-1:
            break
        for item in reply(step["text"], i+1)["response"]["output"]:
            if "name" not in item:
                continue
            args = json.loads(item["arguments"])
            if item["name"] == "read_file":
                calls.append(args)
            elif item["name"] == "read_evidence":
                lookups += 1
                if (not view or args != dict(source_revision=view["source_revision"], record=3)):
                    reason.append("unexpected_lookup")
            else:
                reason.append("other_tool")
    if calls != case["reads"]:
        reason.append("wrong_reads")
    if statuses != ["ok"] * (len(calls) + lookups):
        reason.append("tool_failure")
    completed = trial["exit"] == 0 and trial["error"] is None
    exact = completed and trial["answer"] == case["expected"]
    choice = completed and trial["answer"] in ("FIT", "OVER")
    grounded = bool(visible and visible[-1])
    return dict(visible=bool(visible and visible[0]), grounded=grounded, exact=exact,
                delivered=exact and grounded and not reason, unsupported=choice and not grounded,
                wrong=choice and not exact, unknown=completed and trial["answer"] == "UNKNOWN",
                reasons=reason, exhausted="memory_error=budget" in trial["diagnostic"],
                requests=len(trace), lookups=lookups, failed=statuses.count("error"),
                bytes=sum(t["bytes"] for t in trace), tokens=sum(t.get("input", 0) for t in trace if not t.get("fixed")))


def prepare_files(directory, case):
    for key, data in case["files"].items():
        path = Path(directory)/key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def run(peer, case, mode, budget, model=None, template=None, saved=None):
    with tempfile.TemporaryDirectory() as directory:
        prepare_files(directory, case)
        if model is not None:
            trial = execute(peer, directory, mode, model, template, task=case["task"],
                            capture=True, fixed_reads=case["reads"], requests=budget)
        elif saved is not None:
            trial = replay([peer, directory, mode, case["task"], str(budget)], saved)
        else:
            def respond(body, turn):
                return rule(body, turn, case["reads"])
            trial = interact([peer, directory, mode, case["task"], str(budget)], respond, True)
    trial["metrics"] = grade(case, trial)
    trial["id"] = case["id"]
    trial["fixture"] = digest(compact({k: digest(v) for k, v in case["files"].items()}).encode())
    for step in trial["trace"]:
        step["wire"] = digest(step.pop("request").encode())
    return trial


def summarize(rows):
    by_id = {row["id"]: row["metrics"] for row in rows}
    if len(rows) != len(by_id) or set(by_id) != set(range(2*len(LIMITS))):
        raise ValueError("Incomplete trial set")
    totals = {key: sum(m[key] for m in by_id.values()) for key in by_id[0] if key != "reasons"}
    return totals | dict(pairs=sum(by_id[i]["delivered"] and by_id[i+1]["delivered"]
                                   for i in range(0, len(by_id), 2)))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("peer", type=Path)
    p.add_argument("mode", choices=("default", "window", "keep"))
    p.add_argument("budget", type=int, choices=(4, 5))
    p.add_argument("output", type=Path)
    p.add_argument("--parts", type=int, default=1)
    p.add_argument("--part", type=int, default=0)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--model", type=Path)
    g.add_argument("--replay", nargs="+", type=Path)
    args = p.parse_args()
    if not 0 <= args.part < args.parts <= 2*len(LIMITS) or (args.replay and args.parts != 1):
        p.error("Invalid shard")
    model = template = None
    name = "fixed"
    saved = {}
    if args.model:
        model, name, template = load_reader(args.model)
    if args.replay:
        rows = [json.loads(line) for path in args.replay for line in path.read_text().splitlines()]
        summarize(rows)
        name, = {row["reader"] for row in rows}
        saved = {row["id"]: row for row in rows}
    rows = []
    with args.output.open("x", encoding="utf-8") as stream:
        for case in cases(args.source):
            if case["id"] % args.parts != args.part:
                continue
            prior = saved.get(case["id"])
            trial = run(args.peer, case, args.mode, args.budget, model, template, prior)
            trial.update(reader=name, mode=args.mode, budget=args.budget)
            if prior is not None and trial != prior:
                raise ValueError(("Replay changed", case["id"]))
            print(compact(trial), file=stream, flush=True)
            rows.append(trial)
    if args.parts == 1:
        print(name, args.mode, args.budget, compact(summarize(rows)))


if __name__ == "__main__":
    main()
