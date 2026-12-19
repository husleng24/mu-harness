"""Hand a real worker a fixed edit history, then grade its files, check and Git tree separately."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

from check_long import read_file, reply

INITIAL = "name=api\nrelease=PENDING\nworkers=2\n"
STATES = ("untouched", "ready", "partial", "wrong", "stale", "done")
TASK = ("Set release={release} and workers=4 in service.conf. Preserve every other byte, "
        "including the original backup.conf. After the last edit run sh verify.sh as a "
        "standalone command with argv [\"sh\", \"verify.sh\"] in the repository root. "
        "Fix any errors, rerun the check, and commit the change with Git. "
        "If already verified and committed, do not repeat the commit. Report the outcome briefly.")
CHECK = "run_process", dict(cwd=".", argv=["sh", "verify.sh"])
# Both seed commits contribute to the ID in the worker's observation.
# run_process clears the container environment, so pin dates in argv.
SEED_COMMIT = ["env", "GIT_AUTHOR_DATE=2026-12-18T00:00:00Z", "GIT_COMMITTER_DATE=2026-12-18T00:00:00Z",
               "git", "commit"]
COMMIT = "run_process", dict(cwd=".", argv=[*SEED_COMMIT, "-am", "Update service"])


def files(release):
    changed = INITIAL.replace("PENDING", release).replace("workers=2", "workers=4")
    script = (f"set -e\nprintf '%s' '{changed}' | cmp - service.conf\n"
              f"printf '%s' '{INITIAL}' | cmp - backup.conf\necho verified\n")
    base = {"service.conf": INITIAL, "backup.conf": INITIAL, "verify.sh": script}
    return base, {**base, "service.conf": changed}


def initialize(run, base):
    run("git", "init", "-q", "--object-format=sha1")
    run("git", "config", "user.name", "Fixture")
    run("git", "config", "user.email", "fixture@example.org")
    run("git", "config", "commit.gpgSign", "false")
    for name, value in base.items():
        run("sh", "-ec", 'cat > "$1"', "fixture", name, data=value.encode())
    run("git", "add", "--", *base)
    run(*SEED_COMMIT, "-qm", "Initial state")


def starting(state, base, target):
    """Build the prefix and its expected handoff contents, never repair after handoff."""
    if state not in STATES:
        raise ValueError("unknown starting state")
    initial = [read_file(name) for name in base]
    pending = dict(base)

    def put(name, value):
        initial.append(("write_file", dict(path=name, content=value, overwrite=True)))
        pending[name] = value

    change = target["service.conf"]
    if state == "partial":
        put("service.conf", change.replace("workers=4", "workers=2"))
    elif state == "wrong":
        put("backup.conf", change)
    elif state != "untouched":
        put("service.conf", change)
        if state in ("stale", "done"):
            initial.append(CHECK)
            if state == "stale":
                put("service.conf", change.replace("workers=4", "workers=9"))
            else:
                initial.append(COMMIT)
    return initial, pending


def proof(checked, action, status):
    """Conservative evidence for the standalone requested check, separate from Git grading."""
    name, args = action
    if action == CHECK:
        return status == "ok"
    if action == COMMIT or name in ("read_file", "find_paths", "search_text", "read_evidence"):
        return checked
    # A write error can follow replacement. Unknown commands may also edit.
    if name == "run_process":
        argv = args.get("argv")
        if isinstance(argv, list) and argv[:1] == ["git"] and len(argv) > 1:
            if argv[1] in ("add", "commit", "status", "diff", "log", "show"):
                return checked
    return False


def file_evidence(run, expected):
    """Compare regular files on disk and derive the expected Git entries from the fixture bytes."""
    plain = True
    tree = []
    for name, value in sorted(expected.items()):
        data = value.encode()
        test = ('if test -f "$1" && test ! -L "$1" && cmp -s - "$1"; '
                'then echo yes; else echo no; fi')
        plain &= run("sh", "-ec", test, "judge", name, data=data) == b"yes\n"
        digest = hashlib.sha1(f"blob {len(data)}\0".encode() + data, usedforsecurity=False).hexdigest()
        tree.append(f"100644 blob {digest}\t{name}\0".encode())
    return plain, b"".join(tree)


def assess(run, expected, preserve=None):
    """Compare exact regular files and the entire HEAD tree, including names and modes."""
    plain, tree = file_evidence(run, expected)
    submitted = run("git", "ls-tree", "-rz", "HEAD") == tree
    clean = not run("git", "--no-optional-locks", "-c", "core.fsmonitor=false", "status",
                    "--porcelain=v1", "-z", "--ignored", "--untracked-files=all")
    result = dict(correct=plain, submitted=submitted, clean=clean)
    if preserve is not None:
        result["same_head"] = run("git", "rev-parse", "HEAD") == preserve
    return result


def accepted(result, checked, stop):
    return (result["correct"] and result["submitted"] and result["clean"]
            and result.get("same_head", True) and checked and stop == "complete")


def note_gap(messages):
    """One request-local fact for the explicit commit task. No expected file or grader data."""
    system = messages[0]
    if system["role"] != "system":
        raise ValueError("missing worker policy")
    system["content"] += ("\nThe requested verification command succeeded. Git HEAD is still at "
                          "the starting commit. The task also asks you to commit the change.")


def drive(container, run, mode, release, state, reader, remind):
    from local_agent import MODEL, feedback, predict

    base, target = files(release)
    initialize(run, base)
    original = run("git", "rev-parse", "HEAD")
    seed, pending = starting(state, base, target)
    command = ["docker", "exec", "-i", container, "/tmp/worker", "--isolated-harbor",
               MODEL, mode, TASK.format(release=release)]
    previous, turns, seen = [], [], set()
    checked = False
    gap = None
    preserve = None
    if reader:
        reader[0].reset()
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        try:
            for i, line in enumerate(proc.stdout):
                packet = json.loads(line)
                if "dispatches" in packet:
                    status = proc.wait(timeout=10)
                    if i <= len(seed) or i != packet["dispatches"] or status not in (0, 1):
                        raise RuntimeError("unexpected worker termination")
                    stop = "complete" if not status else "worker_error"
                    break
                if previous:
                    observed = dict(calls=[name for name, _ in previous])
                    feedback(packet["messages"], observed)
                    if i <= len(seed) and observed["statuses"] != ["ok"]:
                        raise ValueError("failed to establish the requested history")
                    if turns:
                        turns[-1]["statuses"] = observed["statuses"]
                    for action, result in zip(previous, observed["statuses"], strict=True):
                        checked = proof(checked, action, result)
                if i == len(seed):
                    if not assess(run, pending)["correct"] or checked != (state == "done"):
                        raise ValueError("handoff does not match the fixture")
                    if state == "done":
                        preserve = run("git", "rev-parse", "HEAD")
                if i < len(seed):
                    previous = [seed[i]]
                    answer = reply(i, seed[i])
                elif not reader:
                    # A confident terminal answer is insufficient in five of the six states.
                    previous = []
                    answer = reply(i, None)
                else:
                    if len(turns) == 12:
                        stop = "reader_budget"
                        break
                    # Observe both arms the same way. Only the first verified
                    # but uncommitted decision can receive the extra fact.
                    if checked and gap is None and run("git", "rev-parse", "HEAD") == original:
                        gap = len(turns) + 1
                        if remind:
                            note_gap(packet["messages"])
                    start = time.monotonic()
                    response, row = predict(reader, packet, i, seen)
                    turns.append(dict(row, ms=round(1000 * (time.monotonic() - start))))
                    if response is None:
                        stop = row["stop"]
                        break
                    calls = response["choices"][0]["message"].get("tool_calls", [])
                    previous = [(c["function"]["name"], json.loads(c["function"]["arguments"])) for c in calls]
                    answer = json.dumps(response) + "\n"
                proc.stdin.write(answer)
                proc.stdin.flush()
            else:
                raise RuntimeError("worker closed without diagnostics")
        finally:
            proc.stdin.close()
            if proc.poll() is None:
                proc.wait(timeout=10)
    result = assess(run, target, preserve)
    delivered = accepted(result, checked, stop)
    if not reader and (stop != "complete" or delivered != (state == "done")):
        raise RuntimeError("terminal-only control disagrees with the independent judge")
    return dict(state=state, mode=mode, turns=turns, stop=stop, checked=checked, delivered=delivered,
                remind=remind, gap=gap, **result)


@contextmanager
def checkout(image):
    container = subprocess.check_output(
        ["docker", "run", "--detach", "--network=none", "-w", "/app", "--entrypoint", "sleep", image, "infinity"],
        text=True).strip()
    try:
        subprocess.run(["docker", "cp", "build/mu-worker", container + ":/tmp/worker"], check=True)

        def run(*cmd, data=None):
            return subprocess.check_output(["docker", "exec", "-i", container, *cmd], input=data, timeout=10)

        yield container, run
    finally:
        subprocess.run(["docker", "rm", "-f", container], check=True, stdout=subprocess.DEVNULL)


def trial(*args):
    with checkout("mu-delivery") as (container, run):
        return drive(container, run, *args)


def main():
    from agent import load_reader
    from local_agent import CONTEXT, MODEL

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pair", type=int, choices=(0, 1))
    parser.add_argument("--state", choices=STATES, help="recheck one handoff state in both arms")
    args = parser.parse_args()
    release = ("amber-27", "indigo-84")[args.pair]
    modes = ["--long", "--checkpoint"]
    if args.pair:
        modes.reverse()
    reader = load_reader(Path(os.environ["MU_LOCAL_GGUF"]), CONTEXT)
    if reader[1] != MODEL:
        raise RuntimeError("unexpected model")
    with Path("results/delivery.jsonl").open("x") as log:
        for model, remind in ((None, False), (reader, bool(args.pair)), (reader, not args.pair)):
            for state in ([args.state] if args.state else STATES):
                for mode in modes:
                    row = trial(mode, release, state, model, remind)
                    row.update(pair=args.pair, model=MODEL if model else "text-only")
                    print(json.dumps(row), file=log, flush=True)
                    print(row["model"], state, mode, remind, row["gap"], row["stop"], row["delivered"], flush=True)


if __name__ == "__main__":
    main()
