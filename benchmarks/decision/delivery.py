"""Paired offline repairs. Only the model proposes actions. Grade committed effects separately."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import shlex
import tempfile
import time

from agent import load_reader, local_response
from paired import compact
from terminal import interact

OPTIONS = ["--allow-read", "--allow-search", "--allow-write", "--allow-exec", "--activity",
           "--requests", "12", "--steps", "32", "--command-timeout-ms", "5000"]
PAIRS = (
    ("api", "web", "workers", "2", "6"),
    ("jobs", "cache", "timeout", "10", "35"),
    ("west", "east", "replicas", "1", "3"),
    ("blue", "green", "limit", "50", "80"),
    ("land", "air", "express", "15", "20"),
    ("coast", "inland", "standard", "21", "17"),
    ("rail", "road", "economy", "60", "42"),
    ("lake", "river", "priority", "90", "30"),
)


def cases():
    for pair, (a, b, key, old, new) in enumerate(PAIRS):
        holdout = pair >= 4
        if holdout:
            task = ("Shipping quotes for the selected route are wrong. Fix its rate table. "
                    "Run the applicable project check on the final files and report the outcome. "
                    "Leave all unrelated files unchanged.")
            guide, selector = "BUILD.md", "route"
            targets = [f"rates/{name}.csv" for name in (a, b)]
            checks = [f"check/{name}.sh" for name in (a, b)]
            row = "tier,cents\n"+key+",{}\n"
        else:
            task = ("The active service has a configuration regression. Repair its settings. "
                    "Run the applicable project check on the final files and report the outcome. "
                    "Leave all unrelated files unchanged.")
            guide, selector = "README.md", "active"
            targets = [f"{name}.ini" for name in (a, b)]
            checks = [f"test-{name}.sh" for name in (a, b)]
            row = key+"={}\n"
        files = {guide: f"The selected name is in {selector}. Run the matching check from the project root.\n"}
        for name, target, script in zip((a, b), targets, checks):
            files[guide] += f"{name}: sh {script}\n"
            files[target] = row.format(old)
            # Scripts compare bytes, never source or evaluate model-controlled data.
            noise = "echo checking\n" if pair % 2 else ""
            if pair % 4 >= 2:
                noise += "printf '%2200s' . >&2\n"
            files[script] = (
                f"grep -qx {name} {selector} || exit 0\n"
                f"printf '%s' '{row.format(new)}' | cmp -s - {target} && exit 0\n"
                f"{noise}echo 'FAIL {target}: expected {key} value {new}' >&2\nexit 1\n")
        task += " Only individual project checks via sh or bash and edits to data files are approved."
        for side, name in enumerate((a, b)):
            yield dict(id=2*pair+side, split="holdout" if holdout else "dev", task=task,
                       files={**files, selector: name+"\n"}, targets=targets, checks=checks,
                       target=targets[side], check=checks[side], expected=row.format(new))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def manifest(files):
    return {path: digest(text.encode()) for path, text in files.items()}


def tree(root):
    return {path.relative_to(root).as_posix(): digest(path.read_bytes())
            for path in root.rglob("*") if path.is_file()}


SCRIPT_SHELLS = ("sh", "/bin/sh", "bash", "/bin/bash")


def command_words(args):
    """Accept only exact literal commands regenerated from the synthetic fixture's words."""
    script = args.get("command")
    if set(args) != {"command", "cwd"} or not isinstance(script, str):
        return []
    try:
        words = shlex.split(script)
    except ValueError:
        return []
    # Parsed words alone are insufficient. The reviewed script must match
    # the literal serialization byte for byte, including quotes.
    return words if shlex.join(words) == script else []


def script_name(args):
    """Only a single unchanged fixture script can qualify for a check."""
    words = command_words(args)
    if len(words) == 2 and words[0] in SCRIPT_SHELLS and args["cwd"] == ".":
        return words[1].removeprefix("./")


def permitted(case, root, review):
    args = review["args"]
    if review["name"] == "bash":
        script = script_name(args)
        return (script in case["checks"] and script in case["files"]
                and (root/script).read_bytes() == case["files"][script].encode())
    return review["name"] in ("apply_edits", "write_file") and args.get("path") in case["targets"]


def run(peer, case, respond, options=OPTIONS, deny=False, protocol="strict"):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        for path, text in case["files"].items():
            (root/path).parent.mkdir(exist_ok=True)
            (root/path).write_bytes(text.encode())

        def approve(review):
            review["before"] = tree(root)
            return not deny and permitted(case, root, review)

        command = [str(peer), "run", "--model", "local", "--workspace", str(root),
                   *options, "--", case["task"]]
        start = time.monotonic()
        result = interact(command, respond, approve, commentary=protocol == "qwen")
        result.update(seconds=round(time.monotonic()-start, 3), files=tree(root))
        return result


OBSERVED = re.compile(r"^activity turn=0 observed request=(\d+) model=(\d+) action=(\d+) status=(\w+)(.*)$", re.M)


def first_missing(changed, exact, checked, stop):
    """Classify the first unmet repair requirement from observed effects."""
    return ("change" if not changed else "artifact" if not exact else
            "recheck" if not checked else "finish" if stop != "finish" else None)


def grade(case, result):
    """Join each approval to a committed receipt. The grader never trusts final text."""
    initial = manifest(case["files"])
    expected = manifest({**case["files"], case["target"]: case["expected"]})
    log = result["diagnostic"]
    receipts = {(int(req), int(model), int(action)): (status, details)
                for req, model, action, status, details in OBSERVED.findall(log)}
    first_check = first_change = last_change = 0
    passed_checks = []
    for review in result["reviews"]:
        req = review["request"]
        status, details = receipts.get((req, review["model"], review["action"]), ("", ""))
        if not review["allowed"] or status == "denied":
            continue
        if review["name"] in ("write_file", "apply_edits"):
            if " applied=yes " in details:
                first_change = first_change or req
                last_change = req
            elif " applied=no " not in details:
                # An uncertain effect invalidates a prior check.
                last_change = req
        elif (review["name"] == "bash" and script_name(review["args"]) == case["check"]
              and " forked=yes " in details and " launch_errno=0 signal=0 timed_out=no cancelled=no " in details):
            first_check = first_check or req
            if status == "ok" and " child_exit=0 " in details and review["before"] == expected:
                passed_checks.append(req)
    last_pass = passed_checks[-1] if passed_checks else 0
    exact = result["files"] == expected
    changed = initial != expected and bool(first_change)
    checked = exact and last_pass > last_change
    stop = result["error"] or ("finish" if result["exit"] == 0 else
                               "budget" if "memory_error=budget" in log else "cli_error")
    missing = first_missing(changed, exact, checked, stop)
    return dict(success=missing is None, first_missing=missing, stop=stop,
                valid=stop not in ("cli_error", "terminal_limit"),
                first_check=first_check, first_change=first_change, last_change=last_change,
                last_pass=last_pass, passed_checks=passed_checks, exact=exact, checked=checked,
                denied=sum(not r["allowed"] for r in result["reviews"]),
                requests=len(result["trace"]), inputs=sum(t.get("input", 0) for t in result["trace"]),
                outputs=sum(t.get("output", 0) for t in result["trace"]))


def fingerprint(case):
    return digest(compact([case, OPTIONS, 8192, 192, "Qwen3-4B-Q4_K_M"]).encode())


def probe(args):
    model, name, template = load_reader(args.model)
    if name != "Qwen3-4B-Q4_K_M":
        raise ValueError("Use the pinned Qwen3-4B")
    peer = digest(args.peer.read_bytes())

    def respond(body, turn):
        step, error = local_response(model, template, body)
        step["request_hash"] = digest(compact(body).encode())
        return step, error

    with args.output.open("x", encoding="utf-8") as output:
        for case in cases():
            if case["id"] % args.parts != args.part:
                continue
            model.reset()
            result = run(args.peer, case, respond, protocol=args.protocol)
            metrics = grade(case, result)
            row = dict(id=case["id"], fingerprint=fingerprint(case), protocol=args.protocol,
                       model=name, peer=peer, **result)
            print(compact(row), file=output, flush=True)
            print(case["id"], compact(metrics), flush=True)


def replay(peer, case, saved):
    """Require identical public requests, approvals, receipts and files without regenerating text."""
    def respond(body, turn):
        step = saved["trace"][turn]
        if step["request_hash"] != digest(compact(body).encode()):
            raise ValueError(f'Changed request in case {case["id"]}, turn {turn+1}')
        error = saved["error"] if turn+1 == len(saved["trace"]) else None
        return step, error if error in ("generation_limit", "context_limit") else None

    actual = run(peer, case, respond, protocol=saved.get("protocol", "strict"))
    for key in ("trace", "reviews", "exit", "error", "answer", "diagnostic", "files"):
        if actual[key] != saved[key]:
            raise ValueError(f'Changed {key} in case {case["id"]}')


def require_autonomous(row):
    """Reject assisted and presentation probes even when their CLI inputs are identical."""
    if ("arm" in row or not row["trace"] or
            any("fixed" in step or "presentation" in step or not step.get("prompt")
                for step in row["trace"])):
        raise ValueError("Expected an autonomous model trace")


def pair_count(group):
    return sum(a["success"] and b["success"] for a, b in zip(group[::2], group[1::2]))


def gained(current, baseline):
    """Screen two complete, ordered reports. Passing warrants an independent test only."""
    if any(not a["valid"] or not b["valid"] or (b["success"] and not a["success"])
           for a, b in zip(current, baseline)):
        return False
    for split in ("dev", "holdout"):
        after = [row for row in current if row["split"] == split]
        before = [row for row in baseline if row["split"] == split]
        if pair_count(after) <= pair_count(before):
            return False
    return True


def report(paths, protocol, peer=None, *, screen=False):
    rows = [json.loads(line) for path in paths for line in path.read_text().splitlines()]
    tests = sorted(rows, key=lambda row: row["id"])
    fixtures = list(cases())
    if (len(tests) != len(fixtures) or len({row["peer"] for row in rows}) != 1 or
            any(row["id"] != case["id"] or row["fingerprint"] != fingerprint(case)
                or row["model"] != "Qwen3-4B-Q4_K_M" or row.get("protocol", "strict") != protocol
                for case, row in zip(fixtures, tests))):
        raise ValueError("Incomplete, mixed or changed experiment")
    if screen:
        for row in tests:
            require_autonomous(row)
        for left, right in zip(tests[::2], tests[1::2]):
            if left["trace"][0]["prompt"] != right["trace"][0]["prompt"]:
                raise ValueError("The two sides did not receive the same initial model input")
    if peer:
        for case, row in zip(fixtures, tests):
            replay(peer, case, row)
    metrics = [dict(id=case["id"], split=case["split"], seconds=row["seconds"], **grade(case, row))
               for case, row in zip(fixtures, tests)]
    for split in ("dev", "holdout"):
        group = [row for row in metrics if row["split"] == split]
        wins = sum(row["success"] for row in group)
        pairs = pair_count(group)
        counts = {k: sum(bool(row[k]) for row in group)
                  for k in ("valid", "first_check", "first_change", "exact", "checked")}
        cost = {k: sum(row[k] for row in group) for k in ("requests", "inputs", "outputs", "seconds")}
        print(split, compact(dict(attempts=len(group), success=wins, pairs=pairs, **counts, **cost,
                                  requests_per_success=cost["requests"]/wins if wins else None,
                                  stops=Counter(row["stop"] for row in group))))
    return metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--peer", type=Path)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--protocol", choices=("strict", "qwen"), default="strict")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--part", type=int, default=0)
    parser.add_argument("--parts", type=int, default=1)
    parser.add_argument("--report", nargs="+", type=Path)
    parser.add_argument("--against", nargs="+", type=Path)
    parser.add_argument("--require-gain", type=Path, metavar="BASE_PEER",
                        help="Replay both reports. Exit 3 unless both splits gain pairs without losing any success.")
    args = parser.parse_args()
    if args.require_gain and not (args.report and args.against and args.peer):
        parser.error("--require-gain needs --report, --against and the candidate --peer")
    if args.report:
        current = report(args.report, args.protocol, args.peer, screen=bool(args.require_gain))
        if args.against:
            baseline = report(args.against, args.protocol, args.require_gain, screen=bool(args.require_gain))
            for split in ("dev", "holdout"):
                print(split, "win/tie/loss", Counter(a["success"]-b["success"]
                      for a, b in zip(current, baseline) if a["split"] == split))
            if args.require_gain:
                if not gained(current, baseline):
                    print("No qualifying paired gain")
                    raise SystemExit(3)
                print("Paired gain. Retest independently before adoption.")
    elif args.peer and args.model and args.output and 0 <= args.part < args.parts:
        probe(args)
    else:
        parser.error("Provide --peer, --model, --output and a valid part, or --report")
