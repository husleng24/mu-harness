#!/usr/bin/env python3
"""A failed command blocks edits until manual reconciliation and new approval."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
from tui_pty import Terminal, BINARY
from tui_login import prompt, returned


def run(home, task, options, prompts, status, *, fault=None, refuse=False):
    workspace, store = home / "workspace", home / "journal"
    args = ["run", "--model", "gpt-6.3-astra", "--workspace", str(workspace), "--allow-read",
            "--activity", "--requests", "2", "--steps", "2" if refuse else "5", "--store", str(store), *options, "--", task]
    term = Terminal(home, arguments=args, ready=False, write_mode=fault)
    try:
        for action in prompts:
            start = len(term.data)
            term.wait(b"anything else denies: ", start)
            assert b"Proposed " + action in term.data[start:]
            assert (workspace / "code").read_text() == "before"
            term.send(b"no\n" if refuse else b"yes\n")
        term.finish(status, initialized=False)
        assert term.data.count(b"anything else denies: ") == len(prompts)
        assert (workspace / "attempts").read_text() == "x"
        return term.data
    finally:
        term.close()


def main(root):
    term = Terminal(root, arguments=[])
    try:
        prompt(term)
        returned(term, b"Signed in to Codex")
        term.send(b"/quit\r")
        term.finish()
    finally:
        term.close()
    store, workspace = root / "journal", root / "workspace"
    store.mkdir(mode=0o700)
    workspace.mkdir()
    code = workspace / "code"
    code.write_text("before")
    test = run(root, "RECONCILE-test", ["--allow-write", "--allow-exec"], [b"run_process", b"edit_file"], 1)
    assert code.read_text() == "before"
    assert b"unresolved_effect run=1 request=2 state=published_error" in test, test[-1200:]
    assert b"blocked_request=4" in test and b"mu memory review" in test and b"--reconciled" in test
    read = run(root, "RECONCILE-read", ["--handoff", "1", "--allow-search"], [], 0)
    assert b"Evidence checked" in read and b"unresolved_effect run=1 request=2" in read
    assert b"blocked_request=" not in read
    lost_notice = run(root, "RECONCILE-read", ["--handoff", "2"], [], 1, fault="review-notice")
    assert b"Evidence checked" in lost_notice and b"memory_error=none" in lost_notice
    assert b"Review diagnostic unavailable" in lost_notice and b"mu memory inspect DIR" in lost_notice
    assert b"Journal finalization incomplete" not in lost_notice

    def manage(verb, *args, expected=0):
        result = subprocess.run([BINARY, "memory", verb, str(store), *args], cwd=root, timeout=5,
                                capture_output=True, env={"PATH": "/usr/bin:/bin", "HOME": os.fspath(root)})
        assert result.returncode == expected, result.stderr
        return [json.loads(line) for line in result.stdout.splitlines()]

    manage("review", "2", "2", "--reconciled", expected=1)
    assert sum(row.get("unresolved", 0) for row in manage("inspect")) == 1 and code.read_text() == "before"
    manage("review", "1", "2", "--reconciled")
    assert not any(row.get("unresolved") for row in manage("inspect"))
    denied = run(root, "RECONCILE-fix", ["--handoff", "3", "--allow-write"], [b"edit_file"], 1, refuse=True)
    assert b"status=denied" in denied and code.read_text() == "before"
    fix = run(root, "RECONCILE-fix", ["--handoff", "4", "--allow-write"], [b"edit_file"], 0)
    assert b"Evidence checked" in fix and b"unresolved_effect" not in fix and code.read_text() == "after"


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="mu-reconcile-") as directory:
        main(Path(directory))
