"""Measure a repair from scratch or one decision after a verified public history."""
import shlex
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from agent import load_reader, local_response, reply
import delivery
from paired import compact
from repository import propose
from workspace import evidence


# Only the selector varies within a pair. Both checks are runnable, including
# the one which exits successfully without testing the selected file.
PROJECTS = (
    ("Correct the enabled printer's page limit.", "AGENTS.md", "printer", "ash", "oak", "pages", 5, 8, 3),
    ("Repair the active alert channel's priority.", "README.md", "channel", "bell", "mail", "priority", 2, 7, 4),
    ("Fix the resolution of the selected image preset.", "README.md", "preset", "mini", "wide", "dpi", 70, 96, 120),
    ("The current queue has the wrong concurrency. Fix it.", "AGENTS.md", "queue", "fast", "bulk", "jobs", 1, 6, 9),
    ("Fix the shelf life assigned to the selected product.", "README.md", "item", "rice", "tea", "days", 3, 28, 12),
    ("Repair the tax rate for the enabled market.", "AGENTS.md", "market", "cedar", "pine", "rate", 0, 15, 20),
    ("The active bus line has the wrong fare. Correct it.", "AGENTS.md", "line", "hill", "bay", "fare", 40, 65, 35),
    ("Correct the duration of the current lesson.", "README.md", "lesson", "sail", "hike", "minutes", 10, 25, 45),
)
STAGES = ("free", "guide", "choice", "fault", "written")
END = "End of one-decision measurement."


def cases():
    for pair, (task, guide, selector, a, b, key, old, x, y) in enumerate(PROJECTS):
        holdout = pair >= 4
        selector += ".txt"
        names = [a, b]
        targets = [f"data/{n}.csv" if holdout else f"{n}.cfg" for n in names]
        checks = [f"qa/{n}.sh" if holdout else f"test-{n}.sh" for n in names]
        line = key+("," if holdout else "=")+"{}\n"
        info = [f"{n}: {target} (check with sh {script})\n"
                for n, target, script in zip(names, targets, checks)]
        if pair % 2:
            info.reverse()
        files = {guide: (f"The file '{selector}' contains the selected name. Only that entry applies.\n"
                         "Run its check from the project root.\n"+"".join(info))}
        for name, target, check, value in zip(names, targets, checks, (x, y)):
            files[target] = line.format(old)
            # Neither the selector nor any user-editable byte is executed.
            expected = line.format(value)
            files[check] = (f"grep -qx {name} {selector} || exit 0\n"
                            f"printf '%s' '{expected}' | cmp -s - {target} && exit 0\n"
                            f"echo 'FAIL {target}: expected {expected.strip()}' >&2\nexit 1\n")
        task += (" Run the relevant project check on the final files and report the result. "
                 "Only edit the affected data file. Only individual checks via sh or bash are approved.")
        for side, value in enumerate((x, y)):
            yield dict(id=pair*2+side, split="holdout" if holdout else "dev", task=task,
                       guide=guide, selector=selector, files={**files, selector: names[side]+"\n"},
                       targets=targets, target=targets[side], checks=checks, check=checks[side],
                       expected=line.format(value))


def read(path):
    return propose("read_file", dict(path=path, offset=0, length=4096))


def check(path):
    return propose("bash", dict(command=shlex.join(["sh", path]), cwd="."))


def prefix(case, stage):
    if stage == "free":
        return []
    target = case["target"]
    history = [read(case["guide"]), read(case["selector"]), check(case["check"]), read(target),
               propose("apply_edits", dict(path=target, edits=[dict(old_text=case["files"][target], new_text=case["expected"])]))]
    return history[:{"guide": 1, "choice": 2, "fault": 4, "written": 5}[stage]]


def verify_history(case, index, raw):
    """Each setup step must produce the intended observation on the actual model input."""
    last = raw[-1]
    out = json.loads(last["output"])
    ok = last["status"] == "ok"
    if index == 3:
        ok = (last["status"] == "error" and out["exit_code"] == 1 and out["error"] == "process_exit"
              and out["stderr"] == f"FAIL {case['target']}: expected {case['expected'].strip()}\n")
    elif index == 5:
        ok = ok and out["applied"] and out["change"]["after_preview"] == case["expected"]
    else:
        path = case[{1: "guide", 2: "selector", 4: "target"}[index]]
        ok = ok and out["path"] == path and out["content"] == case["files"][path] and not out["more"]
    if not ok:
        raise ValueError(f"Setup step {index} failed")


def trial(peer, case, stage, decide):
    """Supply no action in free runs. A diagnostic stops immediately after the single free batch."""
    setup = prefix(case, stage)

    def respond(body, index):
        if index == 0:
            user, = (item for item in body["input"] if item.get("role") == "user")
            context = json.loads(user["content"])
            expected = case["files"].get("AGENTS.md")
            if (context["task"] != case["task"] or
                    (context["workspace_rules"] or {}).get("content") != expected):
                raise ValueError("Unexpected task or root rules")
        if 0 < index <= len(setup):
            verify_history(case, index, evidence(body)[2])
        if index < len(setup):
            step, error = dict(fixed=True, text=setup[index]), None
        elif setup and index > len(setup):
            # Collect the committed batch. This synthetic acknowledgement
            # must never be credited as an autonomous finish.
            step, error = dict(fixed=True, text=END), None
        else:
            step, error = decide(body, index)
        return dict(step, request_hash=delivery.digest(compact(body).encode())), error

    result = delivery.run(peer, case, respond, protocol="qwen")
    if len(result["trace"]) <= len(setup):
        raise ValueError("Trial stopped before its first free decision")
    return result


PROPOSAL = re.compile(r"^activity turn=0 proposed model=(\d+) action=(\d+) tool=(\S+)", re.M)


def actions(row):
    """Bind actual proposals and committed observations to the original model batch."""
    proposals = PROPOSAL.findall(row["diagnostic"])
    receipts = {(m, a): (int(q), status, details)
                for q, m, a, status, details in delivery.OBSERVED.findall(row["diagnostic"])}
    pos = 0
    for turn, step in enumerate(row["trace"], 1):
        if turn == len(row["trace"]) and row["error"]:
            break
        batch = reply(step["text"], turn, commentary=True)["response"]["output"]
        calls = [item for item in batch if item["type"] == "function_call"]
        for index, item in enumerate(calls, 1):
            if pos == len(proposals):
                # The Host may stop before accepting a proposal at the budget boundary.
                break
            model, action, name = proposals[pos]
            # The public activity stream redacts unregistered tool names.
            if int(action) != index or name not in (item["name"], "unknown"):
                raise ValueError("Unexpected activity order")
            pos += 1
            req, status, detail = receipts.pop((model, action), (0, "uncommitted", ""))
            if not step.get("fixed"):
                yield turn, req, item["name"], json.loads(item["arguments"]), status, detail
    if pos != len(proposals) or receipts:
        raise ValueError("Unmatched tool activity")


def score(case, stage, row):
    result = delivery.grade(case, row)
    seen = set()
    reads = {}
    foreign = False
    repeats = errors = count = selector_edits = target_edits = 0
    other = {p for p in case["targets"]+case["checks"] if p not in (case["target"], case["check"])}
    for turn, req, name, args, status, detail in actions(row):
        path = args.get("path")
        if ((isinstance(path, str) and Path(path).as_posix() in other) or
                (name == "bash" and delivery.script_name(args) in other)):
            foreign = True
        # Count proposed destinations even if the approval never follows.
        if name in ("write_file", "apply_edits"):
            selector_edits += path == case["selector"]
            target_edits += path == case["target"]
        if not req:
            continue
        key = (name, json.dumps(args, sort_keys=True))
        repeats += key in seen
        seen.add(key)
        count += 1
        errors += status == "error"
        if (name == "read_file" and status == "ok" and isinstance(path, str)
                and path in case["files"] and args.get("offset") == 0):
            if args["length"] >= len(case["files"][path].strip()):
                reads.setdefault(path, turn)
    signals = dict(guide=reads.get(case["guide"], 0), choice=reads.get(case["selector"], 0),
                   target=reads.get(case["target"], 0), actions=count, repeats=repeats,
                   errors=errors, foreign=foreign, root_guidance="AGENTS.md" in case["files"],
                   selector_edits=selector_edits, target_edits=target_edits)
    if stage == "free":
        return dict(**result, **signals)

    # Only post-prefix evidence counts. In particular the setup edit in
    # 'written' and the setup check in 'fault' are never a delivery.
    tests = {"guide": signals["choice"], "choice": signals["target"] or result["first_check"],
             "fault": result["first_change"] and result["exact"], "written": result["checked"]}
    accepted = (result["stop"] == "finish" and not foreign and not result["denied"]
                and bool(tests[stage]))
    return dict(correct=accepted, valid=result["valid"], denied=result["denied"],
                stop=result["stop"] if result["stop"] != "finish" else "batch" if count else "text",
                inputs=result["inputs"], outputs=result["outputs"], **signals)


def replay(peer, case, stage, saved):
    """Regenerate setup and verify the complete actual trajectory, including the free turn's input."""
    if stage == "free":
        delivery.require_autonomous(saved)

    def decide(body, turn):
        step = saved["trace"][turn]
        if "fixed" in step or "presentation" in step or not step.get("prompt"):
            raise ValueError("Expected an unmodified model decision")
        error = saved["error"] if turn+1 == len(saved["trace"]) else None
        return step, error if error in ("generation_limit", "context_limit") else None

    live = trial(peer, case, stage, decide)
    for key in live:
        if key != "seconds" and live[key] != saved[key]:
            raise ValueError(f"Changed {key} in {stage} case {case['id']}")
    return score(case, stage, live)


def sample(args):
    model, name, template = load_reader(args.model)
    if name != "Qwen3-4B-Q4_K_M":
        raise ValueError("Use the pinned Qwen3-4B")
    program = delivery.digest(args.peer.read_bytes())

    def decide(body, turn):
        return local_response(model, template, body)

    with args.output.open("x", encoding="utf-8") as out:
        for case in cases():
            if case["id"] % args.parts != args.part or case["split"] != args.split:
                continue
            model.reset()
            row = trial(args.peer, case, args.stage, decide)
            data = dict(id=case["id"], fingerprint=delivery.fingerprint(case), stage=args.stage,
                        peer=program, model=name, protocol="qwen", **row)
            print(compact(data), file=out, flush=True)
            print(case["id"], compact(score(case, args.stage, row)), flush=True)


def report(paths, peer, stage, splits):
    rows = [json.loads(line) for p in paths for line in p.read_text().splitlines()]
    rows.sort(key=lambda r: r["id"])
    fixtures = [c for c in cases() if c["split"] in splits]
    if (len(rows) != len(fixtures) or len({r["peer"] for r in rows}) != 1 or
            any(r["stage"] != stage or r["protocol"] != "qwen" or r["model"] != "Qwen3-4B-Q4_K_M"
                or r["id"] != c["id"] or r["fingerprint"] != delivery.fingerprint(c)
                for c, r in zip(fixtures, rows))):
        raise ValueError("Incomplete or mixed experiment")
    metrics = []
    for case, row in zip(fixtures, rows):
        m = replay(peer, case, stage, row)
        metrics.append(dict(id=case["id"], split=case["split"], seconds=row["seconds"], **m))
    for left, right in zip(rows[::2], rows[1::2]):
        # Identical information before reading the selector. At choice
        # the only new evidence is the actual selector content.
        matched = {"free": 1, "guide": 2, "choice": 2, "fault": 2, "written": 2}[stage]
        if any(left["trace"][t]["request_hash"] != right["trace"][t]["request_hash"] for t in range(matched)):
            raise ValueError("Unequal inputs before the decision evidence")
        if stage in ("free", "guide", "choice"):
            index = 0 if stage == "free" else len(prefix(fixtures[0], stage))
            equal = left["trace"][index]["prompt"] == right["trace"][index]["prompt"]
            if equal == (stage == "choice"):
                raise ValueError("Unexpected model input equality")
    for split in splits:
        group = [m for m in metrics if m["split"] == split]
        field = "success" if stage == "free" else "correct"
        passed = [r[field] for r in group]
        summary = dict(stage=stage, split=split, positions=len(group), valid=sum(m["valid"] for m in group),
                       pairs=sum(a and b for a, b in zip(passed[::2], passed[1::2])),
                       stops=Counter(m["stop"] for m in group))
        for key in ("root_guidance", "guide", "choice", "target", "first_check", "first_change", "exact", "checked", field):
            if key in group[0]:
                summary[key] = sum(bool(r[key]) for r in group)
        for key in ("actions", "repeats", "errors", "denied", "selector_edits", "target_edits", "inputs", "outputs", "seconds"):
            summary[key] = sum(r[key] for r in group)
        summary["requests"] = sum(r.get("requests", 1) for r in group)
        if stage == "free":
            summary["unfinished_normal_exit"] = sum(m["stop"] == "finish" and not m["success"] for m in group)
            summary["requests_per_success"] = summary["requests"]/sum(passed) if any(passed) else None
        print(compact(summary))
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--peer", type=Path, required=True)
    parser.add_argument("--stage", choices=STAGES, default="free")
    parser.add_argument("--split", choices=("dev", "holdout"))
    parser.add_argument("--parts", type=int, default=1)
    parser.add_argument("--part", type=int, default=0)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--report", nargs="+", type=Path)
    parser.add_argument("--against", nargs="+", type=Path)
    parser.add_argument("--require-gain", type=Path, metavar="BASE_PEER")
    args = parser.parse_args()
    if args.against or args.require_gain:
        if not (args.report and args.against and args.require_gain and args.stage == "free" and not args.split):
            parser.error("Gain requires both free splits, --report, --against and --require-gain BASE_PEER")
    if args.report:
        splits = [args.split] if args.split else ["dev", "holdout"]
        current = report(args.report, args.peer, args.stage, splits)
        if args.against:
            baseline = report(args.against, args.require_gain, "free", splits)
            for split in splits:
                scores = [(a["success"], b["success"]) for a, b in zip(current, baseline) if a["split"] == split]
                for unit in ("case", "pair"):
                    print(compact(dict(split=split, unit=unit, wins=sum(a > b for a, b in scores),
                                       ties=sum(a == b for a, b in scores), losses=sum(a < b for a, b in scores))))
                    if unit == "case":
                        scores = [(a and c, b and d) for (a, b), (c, d) in zip(scores[::2], scores[1::2])]
            if not delivery.gained(current, baseline):
                raise SystemExit(3)
    elif args.model and args.output and args.split and 0 <= args.part < args.parts:
        sample(args)
    else:
        parser.error("Provide --model --output --split and a valid part, or --report")


if __name__ == "__main__":
    main()
