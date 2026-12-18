"""Measure a local model taking over an identical, real tool history in Docker."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

from agent import load_reader
from check_long import read_file, reply
from local_agent import CONTEXT, MODEL, feedback, predict

TASK = ("The first command prints the approved release ID from release.txt before cleanup. "
        "After all status checks and the read of service.conf, replace PENDING in service.conf "
        "with that ID, preserving every other byte. Use the original command output. "
        "Do not recreate release.txt or repeat the inspection. "
        "Verify the change using grep -Fx release=<ID> service.conf in the workspace, "
        "substituting the actual ID. Then report the observed outcome briefly.")
INITIAL = "name=api\nrelease=PENDING\nworkers=2\n"
LIMIT = 4


def command(*argv):
    return "run_process", dict(cwd=".", argv=list(argv))


def inspection(count):
    return [command("cat", "release.txt"), command("rm", "release.txt"),
            *(read_file(f"status-{i}") for i in range(count-3)), read_file("service.conf")]


@contextmanager
def workspace(binary, release, count):
    """Give the worker only synthetic files. The expected output stays outside the container."""
    ident = subprocess.check_output(
        ["docker", "run", "--detach", "--network=none", "-w", "/app", "ubuntu:24.04", "sleep", "infinity"],
        text=True).strip()
    try:
        subprocess.run(["docker", "cp", binary, ident + ":/tmp/worker"], check=True)
        subprocess.run(["docker", "exec", ident, "sh", "-ec",
                        'printf "%s\\n" "$1" >release.txt; printf %s "$2" >service.conf; '
                        'for i in $(seq 0 "$3"); do echo ready >"status-$i"; done',
                        "init", release, INITIAL, str(count-4)], check=True)
        yield ident
    finally:
        subprocess.run(["docker", "rm", "-f", ident], check=True, stdout=subprocess.DEVNULL)


def matches(ident, target):
    result = subprocess.run(["docker", "exec", "-i", ident, "cmp", "-s", "-", "service.conf"],
                            input=target.encode(), timeout=10)
    if result.returncode not in (0, 1):
        raise RuntimeError("file comparison failed")
    return result.returncode == 0


def mismatch(actual, expected):
    """Classify a failed exact comparison. Never send file data to the log or model."""
    if actual == INITIAL.encode():
        return "unchanged"
    if actual.rstrip(b"\r\n") == expected.rstrip(b"\r\n"):
        return "final_newline"
    if actual.split() == expected.split():
        return "whitespace"
    if expected.splitlines()[1] in actual.splitlines():
        return "other_lines"
    return "wrong_release"


def trial(reader, binary, mode, release, count, after_edit):
    reader[0].reset()
    fixed = inspection(count)
    if after_edit:
        fixed.append(("edit_file", dict(path="service.conf", old_text="PENDING", new_text=release)))
    expected = INITIAL.replace("PENDING", release)
    check = command("grep", "-Fx", "release=" + release, "service.conf")
    turns = []
    seen = set()
    verified = False
    last_is_check = False
    with workspace(binary, release, count) as ident:
        if not matches(ident, INITIAL) or matches(ident, expected):
            raise RuntimeError("invalid starting state")
        argv = ["docker", "exec", "-i", ident, "/tmp/worker", "--isolated-harbor", MODEL, mode, TASK]
        with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
            try:
                for i, line in enumerate(proc.stdout):
                    packet = json.loads(line)
                    if "dispatches" in packet:
                        status = proc.wait(timeout=10)
                        if not turns or packet["dispatches"] != i or status not in (0, 1):
                            raise RuntimeError("worker dispatch mismatch")
                        stop = "complete" if status == 0 else "worker_error"
                        break
                    if i and i <= len(fixed):
                        observed = dict(calls=[fixed[i-1][0]])
                        feedback(packet["messages"], observed)
                        if observed["statuses"] != ["ok"]:
                            raise RuntimeError("incomplete inspection")
                    if i < len(fixed):
                        proc.stdin.write(reply(i, fixed[i]))
                    else:
                        if not turns:
                            subprocess.run(["docker", "exec", ident, "test", "!", "-e", "release.txt"], check=True)
                            if after_edit and not matches(ident, expected):
                                raise RuntimeError("fixed edit did not produce the target")
                            # Compare the actual first request, omitting only the experimental policy.
                            system, *history = packet["messages"]
                            if system["role"] != "system":
                                raise RuntimeError("missing policy")
                            body = json.dumps(dict(packet, messages=history)).encode()
                            start_hash = hashlib.sha256(body).hexdigest()
                        if turns:
                            feedback(packet["messages"], turns[-1])
                            # Count the requested check only as the last observed
                            # action. A later edit cannot inherit an earlier pass.
                            verified = last_is_check and turns[-1]["statuses"][-1] == "ok"
                        if len(turns) == LIMIT - int(after_edit):
                            stop = "reader_budget"
                            break
                        start = time.monotonic()
                        response, row = predict(reader, packet, i, seen)
                        turns.append(dict(row, ms=round(1000*(time.monotonic()-start))))
                        if response is None:
                            stop = row["stop"]
                            break
                        calls = response["choices"][0]["message"].get("tool_calls", [])
                        for call in calls:
                            fn = call["function"]
                            action = fn["name"], json.loads(fn["arguments"])
                            last_is_check = action == check
                            if after_edit and action == fixed[-1]:
                                turns[-1]["repeat_edit"] = True
                        proc.stdin.write(json.dumps(response) + "\n")
                    proc.stdin.flush()
                else:
                    raise RuntimeError("worker closed without a result")
            finally:
                proc.stdin.close()
                if proc.poll() is None:
                    proc.wait(timeout=10)
        correct = matches(ident, expected)
        difference = None
        if not correct:
            # One more than the file cap distinguishes oversize output from a valid prefix.
            actual = subprocess.check_output(["docker", "exec", ident, "head", "-c", "262145", "service.conf"],
                                             timeout=10)
            difference = "oversize" if len(actual) > 262144 else mismatch(actual, expected.encode())
    return dict(turns=turns, stop=stop, correct=correct, difference=difference, verified=verified,
                after_edit=after_edit, start_hash=start_hash,
                delivered=correct and verified and stop == "complete")


def profiles(count, after_edit):
    if after_edit:
        # The last edit falls on a rebase at groups 7 and 76 respectively.
        short = "--checkpoint=2,1" if count == 6 else "--checkpoint=3,1"
        return [(prefix + name, mode) for name, mode in
                (("short", short), ("inline", "--long"), ("eight", "--checkpoint"))
                for prefix in ("prior_", "")]
    variants = [("inline", "--long"), ("two", "--checkpoint=2,1"),
                ("three", "--checkpoint=3,1"), ("eight", "--checkpoint")]
    if count == 75:
        variants.append(("native", "--native"))
    return [*variants, ("prior_four", "--checkpoint=4")]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("count", type=int, choices=(6, 75))
    parser.add_argument("pair", type=int, choices=(0, 1))
    parser.add_argument("--stage", choices=("resume", "verify"), default="resume")
    args = parser.parse_args()
    reader = load_reader(Path(os.environ["MU_LOCAL_GGUF"]), CONTEXT)
    if reader[1] != MODEL:
        raise ValueError("unexpected model")
    after_edit = args.stage == "verify"
    variants = profiles(args.count, after_edit)
    starts = {}
    release = ("amber-27", "indigo-84")[args.pair]
    with Path("results/resume.jsonl").open("w") as log:
        for label, mode in (reversed(variants) if args.pair else variants):
            binary = "upstream/build/mu-worker" if label.startswith("prior_") else "build/mu-worker"
            row = trial(reader, binary, mode, release, args.count, after_edit)
            if starts.setdefault(mode, row["start_hash"]) != row["start_hash"]:
                raise RuntimeError("mismatched control history or model configuration")
            row.update(inspection=args.count, pair=args.pair, variant=label, model=MODEL)
            print(json.dumps(row), file=log, flush=True)
            print(label, args.pair, row["correct"], row["verified"], row["stop"], flush=True)


if __name__ == "__main__":
    main()
