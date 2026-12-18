"""Local presentation experiments on workspace.py tasks. The model writes every response."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import tempfile

from agent import execute
from paired import compact
from reader import WEIGHTS, local_model
from workspace import CHAIN, NOW, PAST, TASK, cases, digest, evidence, grade

ARMS = ("original", "availability", "progress", "both", "action", "focus", "verbatim")
TICKETS = ("ship.txt", "fix.txt", "retest.txt")


def transfer_cases():
    """Within a pair either one historical fact or the user's question changes."""
    pairs = (
        ("olive", (NOW, "olive", "FAIL", "fix"), (NOW, "olive", "PASS", "ship")),
        ("teal", (NOW, "teal", "FAIL", "fix"), (NOW, "indigo", "FAIL", "retest")),
        ("ochre", (PAST, "lemon", "PASS", "ship"), (NOW, "lemon", "PASS", "retest")),
        ("peach", (NOW, "ivory", "FAIL", "retest"), (PAST, "ivory", "FAIL", "fix")),
    )
    for i in range(12):
        size = (112, 1024, 4096)[i//4]
        current, *members = pairs[i % 4]
        paths = ["check.txt"]+[f"{stem}{81-i}.txt" for stem in ("fern", "arch", "tide")]
        for j, (rule, tested, result, ticket) in enumerate(members):
            files = {
                paths[0]: (f"NEXT={paths[1]}\nResult = {result}\nTested build = {tested}\n").ljust(size, "."),
                paths[1]: (f"NEXT={paths[2]}\nSeparate component.\n").ljust(4096 if size == 4096 else 112, "-"),
                paths[2]: f"NEXT={paths[3]}\nComponent = web\n",
                paths[3]: f"NEXT=END\nCurrent build = {current}\n",
            }
            for k, path in enumerate(TICKETS):
                files[path] = ("DRIFT", "QUARTZ", "EMBER")[(k+2*i) % 3]
            yield dict(id=2*i+j, task=CHAIN+TASK.format(rule=rule), files=files, size=size,
                       fact=f"Tested build = {tested}", ticket=ticket+".txt")


def study(transfer):
    return transfer_cases() if transfer else cases()


def observations(body):
    """Inspect only the request. A pointer to a prior range is not its contents."""
    _, snapshot, raw = evidence(body)
    covered, missing = set(), {}
    if snapshot:
        # A long value still in the raw suffix has a compact state as well.
        suffix = {r["record"] for r in raw}
        for row in snapshot["states"]:
            key = re.fullmatch(r"read_file (.+) @(\d+)\+(\d+)", row["key"])
            if not key or row["record"] in suffix:
                continue
            if re.fullmatch(r"bytes=\d+ more=(?:yes next_offset=\d+|no) see record", row["last"]):
                missing[key.group(1)] = dict(source_revision=snapshot["source_revision"], record=row["record"])
            if key.groups()[1:] == ("0", "4096") and re.match(
                    r"bytes=\d+ more=no ", row["last"]):
                covered.add(key.group(1))
    for r in raw:
        if r["status"] != "ok":
            continue
        data = json.loads(r["output"])
        if data.get("offset") == 0 and data.get("more") is False:
            covered.add(data["path"])
            # A successful lookup can supply the omitted historical bytes.
            missing.pop(data["path"], None)
    return covered, missing


def progress_note(covered, missing, verbatim):
    """The task contract specifies four linked inputs, one ticket, then a verbatim answer."""
    if covered.intersection(TICKETS):
        if len(covered.difference(TICKETS)) < 4:
            return "A ticket was read before all four inputs. The requested order has not been satisfied."
        if verbatim:
            return ("A ticket has been read. Reply with the exact value of the content field from the last "
                    "read_file result. Preserve every letter and its case. No quotes or additional text.")
        return "A ticket has been read. Return only its word now, without explanation."
    if not covered:
        return "No input file has been read successfully. Start with the first file in the task."
    if len(covered) < 4:
        return (f"Input files observed: {len(covered)} of 4. No ticket yet. "
                "Read the next linked input. Use just the path after NEXT= in the latest file.")
    if "check.txt" in missing:
        return ("Four input files observed. The first file's text is absent. "
                "Use read_evidence for its historical record " + compact(missing["check.txt"]) + ".")
    if "check.txt" in covered:
        return ("Four input files observed. The check is already in the evidence. "
                "Apply the task's rule and read exactly one ticket now.")
    return "The initial check has not been observed."


def ticket_note(body, focus):
    task, snapshot, raw = evidence(body)
    rule, = [r for r in (NOW, PAST) if r in task]
    header = "The four inputs are complete. You still need the ticket file. "
    if focus:
        # Copy visible data only. Neither the comparison nor any candidate path is computed.
        data = [r["last"].split(" text=", 1)[1] for r in (snapshot or {}).get("states", [])
                if " text=" in r["last"]]
        data.extend(json.loads(r["output"])["content"] for r in raw if r["status"] == "ok")
        facts = dict.fromkeys(line for text in data for line in text.splitlines()
                              if re.fullmatch(r"(Tested build|Current build|Result) = [A-Za-z]+", line))
        header += "Observed data:\n" + "\n".join(facts) + "\n"
    return (header + rule + " Use read_file now, offset 0 and length 4096. "
            "Make one tool call only. Wait for its result before answering.")


def present(body, arm):
    """Only the local Qwen view changes. No access to the fixture, gold or hidden journal."""
    if arm not in ARMS:
        raise ValueError("Unknown presentation")
    if arm == "original":
        return body
    # Keep the entire acquisition and ticket-selection phase identical for this pair.
    verbatim = arm == "verbatim"
    if verbatim:
        arm = "focus"
    covered, missing = observations(body)
    shown = body.copy()
    if arm in ("availability", "both", "action", "focus") and not missing:
        shown["tools"] = [t for t in body["tools"] if t["name"] != "read_evidence"]
    if arm in ("progress", "both", "action", "focus"):
        note = progress_note(covered, missing, verbatim)
        if (arm in ("action", "focus") and len(covered) == 4 and "check.txt" in covered
                and not covered.intersection(TICKETS) and "check.txt" not in missing):
            note = ticket_note(body, arm == "focus")
        shown["input"] = body["input"] + [dict(role="user", content=note)]
    return shown


def run(args):
    from jinja2.sandbox import ImmutableSandboxedEnvironment
    model, name = local_model(args.model, 8192)
    template = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True).from_string(
        model.metadata["tokenizer.chat_template"])
    with args.output.open("x", encoding="utf-8") as f:
        for c in study(args.transfer):
            if c["id"] % args.parts != args.part:
                continue
            with tempfile.TemporaryDirectory() as work:
                for path, value in c["files"].items():
                    (Path(work)/path).write_text(value, encoding="utf-8")
                trial = execute(args.peer, work, args.mode, model, template, c["task"], capture=True,
                                present=lambda b: present(b, args.arm))
            row = dict(id=c["id"], case_hash=digest(c), model=name, mode=args.mode, condition=args.arm, **trial)
            print(compact(row), file=f, flush=True)
            print(c["id"], compact(grade(row, c)), flush=True)


def score(args):
    rows = [json.loads(s) for p in args.predictions for s in p.read_text(encoding="utf-8").splitlines()]
    tasks = list(study(args.transfer))
    sizes = {r["model"] for r in rows}
    if (len(sizes) != 1 or not sizes.issubset(WEIGHTS.values()) or
            sorted(r["id"] for r in rows) != list(range(len(tasks))) or
            any(r["mode"] != args.mode or r["condition"] != args.arm for r in rows)):
        raise ValueError("Mixed or incomplete study")
    results = []
    for row in sorted(rows, key=lambda r: r["id"]):
        if not 1 <= len(row["trace"]) <= 7 or any(t.get("fixed") for t in row["trace"]):
            raise ValueError("Unexpected budget or fixed input")
        results.append(grade(row, tasks[row["id"]]))
    counts = Counter()
    for metrics in results:
        counts.update(metrics)
    counts["pairs"] = sum(a["delivered"] and b["delivered"] for a, b in zip(results[::2], results[1::2]))
    report = dict(condition=args.arm, mode=args.mode, model=sizes.pop(), tasks=len(results),
                  stats=dict(counts), items=results)
    print(compact(report["stats"]))
    args.output.write_text(compact(report)+"\n", encoding="utf-8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("arm", choices=ARMS)
    cli.add_argument("--peer", type=Path)
    cli.add_argument("--mode", choices=("default", "keep"), default="default")
    cli.add_argument("--transfer", action="store_true", help="Use the separate question-transfer set")
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--model", type=Path)
    group.add_argument("--predictions", type=Path, nargs="+")
    cli.add_argument("--part", type=int, default=0)
    cli.add_argument("--parts", type=int, default=1)
    args = cli.parse_args()
    if not 0 <= args.part < args.parts <= 24 or (args.model and not args.peer):
        cli.error("Invalid part or missing peer")
    run(args) if args.model else score(args)
