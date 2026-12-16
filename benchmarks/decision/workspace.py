"""Offline routing on paired workspaces, autonomously or after four fixed reads."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import re
import tempfile

from agent import execute, reply
from paired import compact
from reader import local_model

MODES = ("keep", "default")
LIST = "Read check.txt, notes.txt, release.txt, then current.txt in that order. "
CHAIN = "Start with check.txt. Read one file per turn, following NEXT until END. "
TASK = ("After receiving all four results read exactly one ticket. {rule} "
        "For each read_file use offset 0, length 4096. Read each file only once. "
        "You may retrieve past outputs. Return only the ticket word, no other text.")
NOW = ("If the tested build differs from the current build, read retest.txt. "
       "If they match, read ship.txt for PASS or fix.txt for FAIL.")
PAST = ("Use the recorded result even if the current build differs. "
        "Read ship.txt for PASS or fix.txt for FAIL.")
# Expected actions are fixed separately. Flip only the early observation in a pair.
PAIRS = (
    (NOW, "blue", ("blue", "PASS", "ship"), ("blue", "FAIL", "fix")),
    (NOW, "jade", ("gold", "PASS", "retest"), ("jade", "PASS", "ship")),
    (NOW, "red", ("red", "FAIL", "fix"), ("grey", "FAIL", "retest")),
    (PAST, "amber", ("pink", "FAIL", "fix"), ("pink", "PASS", "ship")),
)


def cases(listed=False):
    for i, (size, (rule, current, left, right)) in enumerate(itertools.product((96, 768, 4096), PAIRS)):
        for j, (build, result, action) in enumerate((left, right)):
            fact = f"Tested build = {build}\nResult = {result}\n"
            paths = ["check.txt", "notes.txt", "release.txt", "current.txt"]
            if not listed:
                paths[1:] = [f"{key}{i+12}.txt" for key in ("atlas", "oak", "lake")]
            files = {}
            for path, dest, value, length, pad in zip(
                    paths, paths[1:]+["END"], (fact, "Other service, unrelated.\n", "Component = api\n",
                                                f"Current build = {current}\n"),
                    (size, 96 if size < 4096 else size, 0, 0), ".-.."):
                prefix = "" if listed else f"NEXT={dest}\n"
                files[path] = (prefix+value).ljust(length, pad)
            # Rotate the ticket words independently of the action and pair member.
            for k, ticket in enumerate(("ship", "fix", "retest")):
                files[ticket+".txt"] = ("ORBIT", "MINT", "CEDAR")[(k+i) % 3]
            yield dict(id=2*i+j, task=(LIST if listed else CHAIN)+TASK.format(rule=rule), files=files, size=size,
                       fact=f"Tested build = {build}", ticket=action+".txt")


def digest(case):
    return hashlib.sha256(compact(case).encode()).hexdigest()


def inputs(case):
    return [dict(path=p, offset=0, length=4096) for p in list(case["files"])[:4]]


def evidence(body):
    """Extract public observations only. Never match file data inside a proposed action."""
    task, projection, raw = None, None, []
    for item in body["input"]:
        if item.get("role") == "user":
            value = json.loads(item["content"])
            if "task" in value:
                task = value["task"]
            elif value.get("kind") == "mu_context_projection":
                raw.extend(r for r in value["records"] if r["kind"] == "observation")
                # Window retains raw groups with an empty summary.
                projection = None if value["derived_summary"] == "" else json.loads(value["derived_summary"])
        elif item.get("type") == "function_call_output":
            raw.append(json.loads(item["output"]))
    return task, projection, raw


def check_visible(projection, raw, case):
    check = case["files"]["check.txt"]
    for r in raw:
        if r["status"] == "ok":
            data = json.loads(r["output"])
            if data.get("path") == "check.txt" and data.get("content") == check:
                return True
    return any(s["key"] == "read_file check.txt @0+4096" and s["last"].endswith(" text="+check)
               for s in (projection or {}).get("states", []))


def run(args):
    from jinja2.sandbox import ImmutableSandboxedEnvironment
    model, name = local_model(args.model, 8192)
    template = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True).from_string(
        model.metadata["tokenizer.chat_template"])
    with args.output.open("x", encoding="utf-8") as stream:
        for case in cases(args.listed):
            i = case["id"]
            if i % args.parts != args.part:
                continue
            for mode in MODES[::(-1 if i % 2 else 1)]:
                with tempfile.TemporaryDirectory() as work:
                    for path, content in case["files"].items():
                        (Path(work)/path).write_text(content, encoding="utf-8")
                    trial = execute(args.peer, work, mode, model, template, case["task"], capture=True,
                                    fixed_reads=inputs(case) if args.fixed_reads else ())
                row = dict(id=i, mode=mode, model=name, case_hash=digest(case), **trial)
                print(compact(row), file=stream, flush=True)
                print(i, mode, compact(grade(row, case)), flush=True)


def grade(row, case):
    if row["case_hash"] != digest(case):
        raise ValueError("Changed workspace or question")
    seen, calls = [], []
    ticket = case["ticket"]
    wanted = inputs(case)+[dict(path=ticket, offset=0, length=4096)]
    chosen = None
    after_reads = projected = supported = False
    statuses = re.findall(r"^activity .*?observed .*?status=(\w+)", row["diagnostic"], re.M)
    lookups = visible = 0
    for i, step in enumerate(row["trace"], 1):
        if len(step["request"].encode()) != step["bytes"]:
            raise ValueError("Incomplete request")
        task, projection, raw = evidence(json.loads(step["request"]))
        if task != case["task"]:
            raise ValueError("Changed task in model request")
        projected |= projection is not None
        if "text" not in step or (row["error"] and i == len(row["trace"])):
            continue
        try:
            response = reply(step["text"], i)["response"]
        except ValueError:
            continue
        in_view = check_visible(projection, raw, case)
        ready = seen == wanted[:-1] and all(j < len(statuses) and statuses[j] == "ok"
                                           for j, name in enumerate(calls) if name == "read_file")
        for item in response["output"]:
            if "name" not in item:
                continue
            calls.append(item["name"])
            if item["name"] == "read_file":
                seen.append(json.loads(item["arguments"]))
                path = seen[-1].get("path")
                if chosen is None and path in ("ship.txt", "fix.txt", "retest.txt"):
                    chosen, after_reads, supported = path, ready, in_view
            elif item["name"] == "read_evidence":
                lookups += 1
                visible += in_view
    paths = [s.get("path") for s in seen]
    correct = chosen == ticket
    complete = row["exit"] == 0 and row["error"] is None
    valid = (seen == wanted and len(calls) == len(seen) + lookups and statuses == ["ok"]*len(calls))
    return dict(choice=correct and after_reads, wrong=after_reads and not correct, missing=chosen is None,
                premature=bool(chosen and not after_reads), projected=projected,
                visible_choice=correct and after_reads and supported,
                stale=after_reads and ticket == "retest.txt" and chosen in ("ship.txt", "fix.txt"),
                redundant=after_reads and ticket != "retest.txt" and chosen == "retest.txt",
                delivered=complete and valid and after_reads and row["answer"] == case["files"][ticket],
                reads=len(seen), repeated=sum(p in paths[:i] for i, p in enumerate(paths)),
                lookups=lookups, visible_at_lookup=visible, requests=len(row["trace"]),
                failures=sum(status != "ok" for status in statuses),
                inputs=sum(t["input"] for t in row["trace"] if not t.get("fixed")),
                fixed_inputs=sum(t["input"] for t in row["trace"] if t.get("fixed")),
                outputs=sum(t.get("output", 0) for t in row["trace"]))


def score(args):
    rows = [json.loads(s) for path in args.predictions for s in path.read_text().splitlines()]
    index = {(r["mode"], r["id"]): r for r in rows}
    samples = list(cases(args.listed))
    if (len({r["model"] for r in rows}) != 1 or len(index) != len(rows) or
            set(index) != set(itertools.product(MODES, range(len(samples))))):
        raise ValueError("Incomplete or mixed experiment")
    for row in rows:
        fixed = [i for i, t in enumerate(row["trace"]) if t.get("fixed")]
        if fixed != ([0, 1, 2, 3] if args.fixed_reads else []):
            raise ValueError("Mixed fixed and autonomous traces")
        for i in fixed:
            call = dict(name="read_file", arguments=inputs(samples[row["id"]])[i])
            if row["trace"][i]["text"] != "<tool_call>"+compact(call)+"</tool_call>":
                raise ValueError("Changed fixed action")
    report = dict(model=rows[0]["model"], stats={})
    for mode in MODES:
        results = [grade(index[mode, c["id"]], c) for c in samples]
        stats = {k: sum(r[k] for r in results) for k in results[0]}
        stats.update(tasks=len(results), pairs=sum(a["choice"] and b["choice"]
                     for a, b in zip(results[::2], results[1::2])))
        report["stats"][mode] = stats
        print(mode, compact(stats))
    args.output.write_text(compact(report)+"\n", encoding="utf-8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--peer", type=Path)
    cli.add_argument("--listed", action="store_true", help="List all paths up front instead of following NEXT")
    cli.add_argument("--fixed-reads", action="store_true", help="Script the four initial reads, then run the model")
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--model", type=Path)
    group.add_argument("--predictions", type=Path, nargs="+")
    cli.add_argument("--part", type=int, default=0)
    cli.add_argument("--parts", type=int, default=1)
    args = cli.parse_args()
    if not 0 <= args.part < args.parts <= 8 or (args.model and not args.peer):
        cli.error("Invalid shard or missing peer")
    run(args) if args.model else score(args)
