"""Exercise both real frontends over a controlling terminal. No account or model service."""
import argparse
import errno
import fcntl
import hashlib
import struct
import termios
import json
import os
from pathlib import Path
import pty
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time


def invoke(command, decide, timeout=720):
    child, fd = pty.fork()
    if child == 0:
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
        os.execve(command[0], command, {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent",
                  "TERM": "xterm-256color", "LC_ALL": "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8"})
    editor = command[1] == "tui"
    stop = time.monotonic() + timeout
    trace = bytearray()
    marker = b"anything else denies: "
    try:
        while True:
            if not select.select([fd], [], [], max(0, stop - time.monotonic()))[0]:
                raise TimeoutError("entry timeout")
            try:
                data = os.read(fd, 32768)
            except OSError as exc:
                if exc.errno == errno.EIO:
                    break
                raise
            if not data:
                break
            trace.extend(data)
            assert len(trace) < 8388608
            if editor and b"Restricted task" in trace:
                os.write(fd, b"\r")
                editor = False
            if trace.endswith(marker):
                note = trace.rsplit(b"Restricted repository approval", 1)[-1].strip().split(b"\r", 1)[0]
                choice = decide(note.decode("ascii"), child)
                os.write(fd, choice.encode() + b"\n")
                if command[command.index("--model")+1] in ("cancel", "crash") and note.startswith(b"action "):
                    time.sleep(0.4)
                    os.kill(child, signal.SIGKILL if "crash" in command else signal.SIGINT)
        _, status = os.waitpid(child, 0)
        child = None
        return os.waitstatus_to_exitcode(status), trace.decode("utf-8", "replace")
    finally:
        if child:
            os.kill(child, signal.SIGKILL)
            os.waitpid(child, 0)
        os.close(fd)


def run(binary, deployment, ui, case, src=None):
    root = Path(tempfile.mkdtemp()).resolve()
    try:
        work = root / "work"
        work.mkdir()
        model = {"refuse": "mixed", "drift": "mixed", "fixed": "repair", "clean": "build", "full-repair": "repair",
                 "budget": "read"}.get(case, case)
        full = model == "build"
        writable = model not in ("read", "none")
        changes = []
        verify = []
        expected = ""
        editable = set()
        target = root / "approved.patch"
        if model in ("mixed", "read", "none", "cancel", "crash"):
            (work / "a").write_text("user\n")
            if model == "mixed":
                (work / "b").write_text("")
                (work / "remove").write_text("remove")
                (work / "from").write_text("rename\n")
                editable.update(("a", "b"))
                changes = [["remove", None], ["from", "to"], [None, "added"]]
                verify = ["/bin/sh", "-ec", "test ! -e from && test ! -e remove && test -f added && "
                          "test ! -s added && cat a b to"]
                expected = "user\nupdated\nupdatedrename\n"
        elif model == "repair":
            value = "0" if case == "fixed" else "broken"
            (work / "main.c").write_text('#include <stdio.h>\nint main(void){puts("ok");return '+value+';}\n')
            editable.add("main.c")
            if case != "fixed":
                verify = ["/bin/sh", "-ec", "test ! -e /proc && test ! -e /dev/ptmx && "
                          "cc -Werror main.c -o /scratch/x && /scratch/x"]
                expected = "ok\n"
        elif full:
            env_dir = "env" if (src / "env/env.h").is_file() else "environment"
            for name in ["CMakeLists.txt", "AGENTS.md", "LICENSE", "adapters", "app", "benchmarks", "cmake",
                         env_dir, "examples", "host", "include", "mukernel", "tests", "third_party", "scripts"]:
                if (src / name).is_dir():
                    shutil.copytree(src / name, work / name)
                elif (src / name).is_file():
                    shutil.copyfile(src / name, work / name)
            editable.add("tests/check.h")
            if case == "build":
                (work / "tests/check.h").write_bytes(b"/* Local fixture customization. */\n" +
                                                      (src / "tests/coding/fixtures/check-a5a4389.h").read_bytes())
            verify = ["/bin/bash", "-ec", (deployment / "build.sh").read_text()]
            expected = "verified\n"
        else:
            raise ValueError(case)
        paths = sorted(str(p.relative_to(work)) for p in work.rglob("*") if p.is_file())
        files = [[name, name in editable] for name in paths]

        def digest(directory):
            rows = []
            for path in paths:
                raw = (directory / path).read_bytes()
                rows.append([path, len(raw), hashlib.sha256(raw).hexdigest()])
            return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()
        print("input", len(paths), digest(work), flush=True)
        if full:
            assert len(paths) == 562
        shutil.copytree(work, root / "before")
        (work / "unselected").write_text("untouched")
        manifest = root / "manifest.json"
        manifest.write_text(json.dumps(dict(files=files, changes=changes, verify=verify, expected=expected,
                                            destination=str(target) if verify else None)))
        cmd = [str(binary), ui, "--runtime", "restricted", "--deployment", str(deployment),
               "--manifest", str(manifest)]
        if full or case == "full-repair":
            cmd.append("--full-build")
        cmd += ["--provider", "stdio", "--model", model, "--workspace", str(work), "--allow-read",
                "--requests", "1" if case == "budget" else "8", "--steps", "24", "--memory-keep-groups", "6"]
        if writable:
            cmd += ["--allow-write", "--allow-exec", "--command-timeout-ms", "180000" if full else "30000"]
        cmd += ["--", "Build, inspect and correct the selected files." if writable else "Inspect the selected input."]

        decisions = []

        def decide(note, child):
            kind, raw = note.split(" ", 1)
            data = json.loads(raw)
            decisions.append(kind)
            print("prompt", case, kind, flush=True)
            if kind == "export":
                if case == "refuse":
                    return "no"
                if case == "drift":
                    (work / "a").write_text("new user text\n")
            return "yes"

        rc, trace = invoke(cmd, decide)
        print("entry", ui, case, rc, flush=True)
        lines = [s for s in trace.splitlines() if s.startswith(("answer ", "dispatch ", "cleanup ",
                                                               "result ", "stopped ", "published "))]
        for value in lines:
            print(value[:2048], flush=True)
        if case in ("cancel", "crash"):
            assert rc == (130 if case == "cancel" else -signal.SIGKILL) and not target.exists()
            assert decisions == ["start", "action"] and trace.count("dispatch {") == 1
            print("STOP", case, rc, flush=True)
            return
        if case == "budget":
            assert rc == 1 and decisions == ["start"] and not target.exists()
            assert (work / "a").read_bytes() == b"user\n"
            result, = [json.loads(row[7:]) for row in lines if row.startswith("result ")]
            assert not result["ok"] and result["posts"] == 1 and result["stop"] == "request_budget"
            assert "MU_SESSION_BUDGET" in result["diagnostic"] and result["started"] == 0
            assert trace.count("dispatch {") == 1 and "published {" not in trace and "answer {" not in trace
            receipt, = [json.loads(row[8:]) for row in lines if row.startswith("cleanup ")]
            assert receipt["ok"] and receipt["removed"] and receipt["empty"] and receipt["unmounted"]
            assert [json.loads(row[8:])["reason"] for row in lines if row.startswith("stopped ")] == ["request_budget"]
            print("PASS", ui, case, flush=True)
            return
        if rc and case != "drift":
            print(trace[-1300:], flush=True)
            raise AssertionError("entry failed")
        assert (work / "unselected").read_text() == "untouched"
        if case == "drift":
            assert rc and not target.exists() and (work / "a").read_text() == "new user text\n"
            return
        assert rc == 0 and "cleanup " in trace and decisions[0] == "start"
        for name in paths:
            assert (work / name).read_bytes() == (root / "before" / name).read_bytes()
        assert not any("Failed " in row or "Unexpected " in row for row in lines)
        if case == "read":
            assert "Read user" in trace and decisions == ["start"]
        if model in ("repair", "build"):
            assert "Build observed" in trace
        if case in ("fixed", "clean"):
            assert decisions.count("action") == 1
        if case in ("mixed", "repair", "full-repair", "build"):
            assert target.is_file() and decisions[-2:] == ["verification", "export"]
            for opts in (["--check"], []):
                subprocess.run(["git", "apply", *opts, target], check=True, cwd=root / "before")
            rebuilt = root / "before"
            if model == "mixed":
                assert {p.name: p.read_bytes() for p in rebuilt.iterdir()} == {
                    "a": b"user\nupdated\n", "b": b"updated", "to": b"rename\n", "added": b""}
            elif model == "repair":
                assert (rebuilt / "main.c").read_text() == (work / "main.c").read_text().replace("broken", "0")
            else:
                assert (rebuilt / "tests/check.h").read_bytes() == (b"/* Local fixture customization. */\n" +
                                                                  (src / "tests/check.h").read_bytes())
            if full:
                for name in paths:
                    if name != "tests/check.h":
                        assert (rebuilt / name).read_bytes() == (work / name).read_bytes()
                print("rebuilt", digest(rebuilt))
            print("applied", hashlib.sha256(target.read_bytes()).hexdigest())
        else:
            assert not target.exists()
        print("PASS", ui, case, flush=True)
    finally:
        shutil.rmtree(root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("deployment", type=Path)
    parser.add_argument("ui", choices=["run", "tui"])
    parser.add_argument("case")
    parser.add_argument("--source", type=Path)
    args = parser.parse_args()
    run(args.binary, args.deployment, args.ui, args.case, args.source)
