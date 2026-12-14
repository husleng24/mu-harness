#!/usr/bin/env python3
"""Only an explicitly selected, previewed observation may cross a reset."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
from tui_login import prompt, returned
from tui_pty import BINARY, Terminal
from tui_session import composer, screen


def main(home):
    root, store = home / "root", home / "journal"
    root.mkdir()
    store.mkdir(mode=0o700)
    (root / "AGENTS.md").write_text("OLD-RULE")
    (root / "fact").write_text("public-fact")

    def memory(command, *more, collection=store):
        result = subprocess.run([BINARY, "memory", command, collection, root, *more], check=True,
                                env={**os.environ, "HOME": str(home)}, capture_output=True)
        return [json.loads(line) for line in result.stdout.splitlines()]

    memory("enable")
    term = Terminal(root, arguments=["--model", "gpt-6.3-astra", "--allow-write", "--allow-exec"],
                    home=home, dimensions=(32, 120), no_color=True, write_mode="swap-store")

    def command(text, expected):
        start = len(term.data)
        term.send(text.encode() + b"\r")
        term.wait(expected.encode(), start, timeout=4)

    try:
        prompt(term)
        returned(term, b"Signed in to Codex")
        command("RECONCILE-select", "COMPLETED")
        command("/handoff 1 2", "Selected observation")
        assert memory("keys")[0]["revision"] == 0
        old = root.rename(home / "old-root")
        root.mkdir()
        command(f"/handoff save fact v1 0 {store}", "Workspace changed")
        second = home / "swap-store"
        second.mkdir(mode=0o700)
        memory("enable", collection=second)
        root.rename(home / "replacement")
        old.rename(root)
        command("/handoff 1 2", "Selected observation")
        command(f"/handoff save fact v1 0 {second}", "Cannot open enabled store")
        assert old.exists() and memory("keys", collection=second)[0]["revision"] == 0
        # An absent rules file still supplies a real root identity. Both CLI
        # paths must reject the replacement before appending or dispatching.
        memory("remember", "key", "v1", "0", "0", "--", "PRIVATE_OTHER", collection=second)
        (old / "AGENTS.md").rename(old / "held-rules")
        for args in (["--store", second], ["--recall", second, "key", "v1"]):
            root.rename(home / "replacement")
            old.rename(root)
            result = subprocess.run(
                [BINARY, "run", "--model", "gpt-6.3-astra", "--allow-read", "--workspace", root,
                 "--requests", "1", *args, "--", "UNEXPECTED_MODEL_CALL"],
                cwd=root, capture_output=True, timeout=5,
                env={**os.environ, "HOME": str(home), "MU_TEST_WRITE": "swap-store"})
            assert result.returncode == 1 and b"No inference sent" in result.stderr, result
            assert old.exists() and b"workspace_rules=absent" in result.stderr
            assert b"PRIVATE_OTHER" not in result.stderr + result.stdout
            assert not subprocess.check_output([BINARY, "memory", "inspect", second], timeout=5)
            assert memory("keys", collection=second)[0]["revision"] == 1
        (old / "held-rules").rename(old / "AGENTS.md")
        root.rmdir()
        old.rename(root)
        assert memory("keys")[0]["revision"] == 0
        command("/handoff 1 2", "Selected observation")
        command("/handoff 2 2", "No matching committed observation")
        command("/handoff", "Select with /handoff")
        command("/handoff 1 2", "Selected observation")
        command("/handoff send RECONCILE-use", "Use /new")
        term.send(b"\x15")
        start = len(term.data)
        term.send(b"/handoff\r\x1b[200~")
        term.wait(b"Selected observation", start)
        term.send(f"/handoff save fact v1 0 {store}\r\x1b[201~".encode())
        term.wait(b"Pasted text only", start, timeout=2)
        assert memory("keys")[0]["revision"] == 0
        term.send(b"\x15")
        command(f"/handoff save fact v1 0 {store}", "Saved user note")
        command("/handoff", "Selected observation")
        command(f"/handoff save fact v1 0 {store}", "Revision conflict")
        assert memory("keys")[0]["revision"] == 1
        note, = memory("find", "v1", "public-fact")
        assert note["source"] == "user" and not note["verified"] and note["source_run"] is None
        assert "RECONCILE-select" not in note["text"] and "OLD-RULE" not in note["text"]
        assert "public-fact" in note["text"] and '"request":2' in note["text"]
        (root / "AGENTS.md").write_text("NEW-RULE")
        (root / "fact").write_text("current-fact")
        command("/new", "Handoff retained")
        command("/handoff", "Selected observation")
        command("/handoff send RECONCILE-use", "Read/send not allowed")
        assert composer(screen(term.data, 32, 120))[1] == ["/handoff send RECONCILE-use"]
        term.send(b"\x15")
        command("/permissions read", "Permissions updated")
        command("/handoff send RECONCILE-use", "Preview with /handoff")
        assert composer(screen(term.data, 32, 120))[1] == ["/handoff send RECONCILE-use"]
        term.send(b"\x15")
        command("/handoff", "Selected observation")
        start = len(term.data)
        term.send(b"\x1b[200~/handoff send RECONCILE-use\r\x1b[201~")
        term.wait(b"Pasted text only", start)
        assert b"RUNNING" not in term.data[start:] and b"COMPLETED" not in term.data[start:]
        term.send(b"\x15")
        command("/handoff send RECONCILE-use", "COMPLETED")
        command("/handoff", "Select with /handoff")
        command("/handoff 1 2", "Selected observation")
        command("/new", "Handoff retained")
        command("/permissions read", "Permissions updated")
        command("RECONCILE-fresh", "COMPLETED")
        command("/handoff", "Select with /handoff")
        term.send(b"/quit\r")
        term.finish()
    finally:
        term.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="mu-handoff-") as directory:
        main(Path(directory))
