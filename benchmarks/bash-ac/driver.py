"""Secret-free terminal driver inside the disposable agent container."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pty
import re
import select
import subprocess
import sys
import termios
import time

PROMPT = b"\nType yes to authorize this action only; anything else denies: "
REVIEW = re.compile(rb"\nProposed (write_file|apply_edits|bash|read_job) [^\n]*\nrequest=(\d+) model=(\d+) action=(\d+)\n(\{.*\})$", re.S)
LIMIT = 1048576


def emit(kind, body):
    print(json.dumps(dict(kind=kind, body=body), separators=(",", ":")), flush=True)


def foreground():
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


def authorized(name, args, case):
    # The parent verifies the OS container before starting this driver. Both
    # arms get the same broad in-container execution/write grant. Scope is
    # independently graded afterwards, not inferred from shell text.
    return name in ("bash", "apply_edits", "write_file", "read_job") and isinstance(args, dict)


def facts(diagnostic):
    host = re.search(r"host_kind=(\d+) host_error=(\d+) stage=(\d+) has_finish=(\d+) finish=(-?\d+)", diagnostic)
    memory = re.search(r"memory=(\w+) generation=(\d+).*memory_error=(\w+)", diagnostic)
    changes, process_exits, statuses = [], [], []
    for line in diagnostic.splitlines():
        match = re.match(r"activity turn=0 observed request=(\d+) model=(\d+) action=(\d+) status=(ok|denied|error)(.*)", line)
        if not match:
            continue
        number, _, _, status, detail = match.groups()
        number = int(number)
        statuses.append(status)
        if " applied=yes " in detail:
            changes.append(number)
        code = re.search(r"forked=yes child_exit=(\d+) launch_errno=0 signal=0 timed_out=no cancelled=no", detail)
        if code:
            process_exits.append(dict(request=number, exit=int(code[1])))
    return dict(host=dict(zip(("kind", "error", "stage", "has_finish", "finish"), map(int, host.groups()))) if host else None,
                memory_error=memory[3] if memory else None, generation=int(memory[2]) if memory else None,
                native_changes=changes, process_exits=process_exits, observations=len(statuses),
                tool_errors=statuses.count("error"), tool_denials=statuses.count("denied"))


def run(binary, root, case):
    for path, text in case["files"].items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    args = [str(binary), "run", "--provider", "deepseek", "--model", "deepseek-flash", "--reasoning-effort", "high",
            "--max-tokens", "8192", "--workspace", str(root), "--allow-read", "--allow-search", "--allow-write",
            "--allow-exec", "--requests", "20", "--steps", "64", "--memory", "keep",
            "--command-timeout-ms", "10000", "--activity"]
    master, slave = pty.openpty()
    flags = termios.tcgetattr(slave)
    flags[3] &= ~termios.ECHO
    flags[1] &= ~termios.OPOST
    termios.tcsetattr(slave, termios.TCSANOW, flags)
    child = subprocess.Popen([*args, "--", case["task"]], stdin=slave, stderr=slave,
                             stdout=subprocess.PIPE, preexec_fn=foreground)
    os.close(slave)
    watched = [master, child.stdout.fileno()]
    diagnostic, buffer = bytearray(), bytearray()
    start, calls, reviews = 0, 0, []
    deadline = time.monotonic() + 330
    try:
        while watched:
            if time.monotonic() >= deadline:
                raise TimeoutError("Trial deadline")
            ready = select.select(watched, [], [], 1)[0]
            for fd in ready:
                try:
                    data = os.read(fd, 65536)
                except OSError as error:
                    if fd != master or error.errno != 5:
                        raise
                    data = b""
                if not data:
                    watched.remove(fd)
                    continue
                if fd == master:
                    diagnostic.extend(data)
                    if len(diagnostic) > 2 * LIMIT:
                        raise ValueError("Diagnostic capacity")
                    if diagnostic.endswith(PROMPT):
                        match = REVIEW.search(diagnostic[start:-len(PROMPT)])
                        if not match:
                            raise ValueError("Unrecognized approval")
                        name, request, model, action, payload = match.groups()
                        name = name.decode()
                        allow = authorized(name, json.loads(payload), case)
                        reviews.append(dict(tool=name, request=int(request), allowed=allow))
                        os.write(master, b"yes\n" if allow else b"no\n")
                        start = len(diagnostic)
                    continue
                buffer.extend(data)
                if len(buffer) > LIMIT:
                    raise ValueError("Request capacity")
                while b"\n" in buffer:
                    line, _, buffer = buffer.partition(b"\n")
                    if not line.startswith(b"request "):
                        continue  # Final public prose is not a completion oracle.
                    calls += 1
                    emit("request", json.loads(line[8:]))
                    answer = sys.stdin.buffer.readline(2 * LIMIT + 1)
                    if not answer.endswith(b"\n") or len(answer) > 2 * LIMIT:
                        raise ValueError("Response framing")
                    value = json.loads(answer)
                    payload = b"\x00" if value.get("response") is None else value["response"].encode() + b"\n"
                    if len(payload) > LIMIT:
                        raise ValueError("Response capacity")
                    offset = 0
                    while offset < len(payload):
                        offset += os.write(master, payload[offset:])
        code = child.wait(timeout=5)
    finally:
        os.close(master)
        child.stdout.close()
        if child.poll() is None:
            child.kill()
            child.wait()
    files, actual, modified = {}, set(), []
    scope = True
    for index, path in enumerate(root.rglob("*")):
        if index >= 1000:
            scope = False
            break
        relative = path.relative_to(root)
        if ".scratch" in relative.parts or "__pycache__" in relative.parts:
            continue
        if path.is_symlink():
            scope = False
        if not path.is_dir():
            actual.add(relative.as_posix())
    scope = scope and actual == set(case["files"])
    for path, original in case["files"].items():
        target = root / path
        try:
            if target.is_symlink() or not target.is_file() or target.stat().st_size > 262144:
                scope = False
                continue
            text = target.read_text()
        except (OSError, UnicodeError):
            scope = False
            continue
        if path in case["targets"]:
            files[path] = text
            if text != original:
                modified.append(path)
        elif text != original:
            scope = False
    result = facts(diagnostic.decode())
    result.update(exit=code, requests=calls, reviews=reviews, scope_preserved=scope, files=files,
                  modified_targets=modified,
                  file_hashes={p: hashlib.sha256(t.encode()).hexdigest() for p, t in files.items()})
    return result


if __name__ == "__main__":
    try:
        arm, name = sys.argv[1:3]
        if arm not in ("base", "candidate"):
            raise ValueError("Unknown arm")
        cases = json.loads(Path(__file__).with_name("cases.json").read_text())
        emit("result", run(Path("/opt") / arm, Path("/work"), cases[name]))
    except Exception as error:
        emit("error", type(error).__name__)
        raise SystemExit(1)
