"""Measure a local model taking over an identical, real tool history in Docker."""
import argparse
from contextlib import contextmanager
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


def trial(reader, binary, mode, release, count):
    reader[0].reset()
    fixed = inspection(count)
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
                        if i < count or packet["dispatches"] != i or status not in (0, 1):
                            raise RuntimeError("worker dispatch mismatch")
                        stop = "complete" if status == 0 else "worker_error"
                        break
                    if i and i <= count:
                        observed = dict(calls=[fixed[i-1][0]])
                        feedback(packet["messages"], observed)
                        if observed["statuses"] != ["ok"]:
                            raise RuntimeError("incomplete inspection")
                    if i < count:
                        proc.stdin.write(reply(i, fixed[i]))
                    else:
                        if i == count:
                            subprocess.run(["docker", "exec", ident, "test", "!", "-e", "release.txt"], check=True)
                        if turns:
                            feedback(packet["messages"], turns[-1])
                            # Count the requested check only as the last observed
                            # action. A later edit cannot inherit an earlier pass.
                            verified = last_is_check and turns[-1]["statuses"][-1] == "ok"
                        if len(turns) == LIMIT:
                            stop = "reader_budget"
                            break
                        start = time.monotonic()
                        response, row = predict(reader, packet, i, seen)
                        turns.append(dict(row, ms=round(1000*(time.monotonic()-start))))
                        if response is None:
                            stop = row["stop"]
                            break
                        calls = response["choices"][0]["message"].get("tool_calls", [])
                        if calls:
                            fn = calls[-1]["function"]
                            last_is_check = (fn["name"], json.loads(fn["arguments"])) == check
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
                delivered=correct and verified and stop == "complete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("count", type=int, choices=(6, 75))
    parser.add_argument("pair", type=int, choices=(0, 1))
    args = parser.parse_args()
    reader = load_reader(Path(os.environ["MU_LOCAL_GGUF"]), CONTEXT)
    if reader[1] != MODEL:
        raise ValueError("unexpected model")
    variants = [("inline", "--long"), ("two", "--checkpoint=2,1"),
                ("three", "--checkpoint=3,1"), ("eight", "--checkpoint")]
    if args.count == 75:
        variants.append(("native", "--native"))
    # Reproduce the original 4/2 trial separately, including its tool declarations.
    variants.append(("prior_four", "--checkpoint=4"))
    release = ("amber-27", "indigo-84")[args.pair]
    with Path("results/resume.jsonl").open("w") as log:
        for label, mode in (reversed(variants) if args.pair else variants):
            binary = "upstream/build/mu-worker" if label == "prior_four" else "build/mu-worker"
            row = trial(reader, binary, mode, release, args.count)
            row.update(inspection=args.count, pair=args.pair, variant=label, model=MODEL)
            print(json.dumps(row), file=log, flush=True)
            print(label, args.pair, row["correct"], row["verified"], row["stop"], flush=True)


if __name__ == "__main__":
    main()
