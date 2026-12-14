#!/usr/bin/env python3
"""Drive one explicit in-turn instruction through a held native transport."""
from pathlib import Path
import sys
import tempfile
import time

sys.dont_write_bytecode = True
from tui_layout import frame
from tui_login import prompt, returned
from tui_pty import Terminal
from tui_session import composer


def exercise(home):
    root = home / "steer"
    root.mkdir()
    (root / "fact").write_text("value-9")
    release = root / "release"
    term = Terminal(root, home=home, arguments=["--model", "gpt-6.3-astra"], no_color=True)

    def command(text, expected):
        start = len(term.data)
        term.send(text.encode() + b"\r")
        term.wait(expected.encode(), start, timeout=4)

    def show(label):
        return frame(term, 30, 100, lambda s: label in s)

    def reject(text, expected):
        command(text, expected)
        assert composer(show(expected))[1] == [text]
        term.send(b"\x15")

    try:
        prompt(term)
        returned(term, b"Signed in to Codex")
        reject("/steer add idle", "Requires a running task")
        for run in (1, 2):
            if run == 2:
                command("/new", "New empty session")
                release.unlink()
                (root / "post-ready").unlink()
            command("STEER-BATCH", "RUNNING")
            if run == 2:
                # Exercise an offer during the request. RUNNING alone can
                # precede workspace opening on the worker thread.
                deadline = time.monotonic() + 4
                while not (root / "post-ready").exists():
                    assert time.monotonic() < deadline
                    term.pump()
                old = root.rename(home / "old")
                root.mkdir()
                reject("/steer add wrong-root", "Workspace changed")
                root.rmdir()
                old.rename(root)
                reject("/steer add  !touch forbidden", "Plain text required")
                reject("/steer add /queue clear", "Plain text required")
                mark = len(term.data)
                term.send(b"\x1b[200~/steer add DUPLICATE\r\x1b[201~")
                term.wait(b"Pasted text only", mark)
                term.send(b"\x15")
                command('/steer add 加二 "原文"', "Pending instruction")
                reject("/steer add DUPLICATE", "One instruction per Run")
                reject("/steer take", "Wait for this Run")
            mark = len(term.data)
            release.touch()
            assert term.approval(run, mark).startswith(f"yes {run}:3 ".encode())
            command("/steer add APPROVAL_TEXT", "COMPLETED")
            page = show("ELEVEN_AFTER_BOTH" if run == 2 else "READ_NINE")
            assert page.count('加二 "原文"') == run - 1
            assert ("Instruction for request #4" in page) == (run == 2)
            assert not (root / "forbidden").exists()
            reject("/steer take", "No unsent instruction")

        for end in ("FINAL", "CANCEL", "LIMIT", "LAST-BATCH"):
            release.unlink()
            command("/new", "New empty session")
            if end in ("LIMIT", "LAST-BATCH"):
                command("/limits 1 8", "Limits changed")
            command("STEER-BATCH" if end == "LAST-BATCH" else "STEER-" + end, "RUNNING")
            command("/steer add UNSENT 原文", "Pending instruction")
            if end == "LAST-BATCH":
                # The final HTTP attempt can return a batch. The subsequent
                # local budget rejection cannot carry a user instruction.
                mark = len(term.data)
                release.touch()
                term.approval(9, mark)
                command("no", "MODEL FAILURE")
                assert not (root / "forbidden").exists()
            elif end != "CANCEL":
                release.touch()
                show("NO_BOUNDARY")
            else:
                term.send(b"\x1b")
                show("CANCELLED")
            page = show("Unsent instruction")
            assert "UNSENT 原文" in page and "Instruction for request" not in page
            if end != "FINAL":
                reject("/steer take", "Use /new before /steer take")
                assert "UNSENT 原文" in show("Unsent instruction")
            command("/new", "New empty session")
            release.touch()
            if end in ("LIMIT", "LAST-BATCH"):
                command("/limits 2 8", "Limits changed")
            command("STEER-FRESH", "COMPLETED")
            reject("/steer add late", "Requires a running task")
            mark = len(term.data)
            if end != "LIMIT":
                command("/steer take", "Instruction restored")
                assert composer(show("Instruction restored"))[1] == ["UNSENT 原文"]
                term.send(b"\x15")
            else:
                command("/steer clear", "Unsent instruction cleared")
            reject("/steer take", "No unsent instruction")
            assert b"RUNNING" not in term.data[mark:]
        term.send(b"\x04")
        term.finish()
    finally:
        term.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="mu-steer-") as directory:
        exercise(Path(directory))
    print("tui_steer: complete batch, separate approval and exact unsent recovery passed")
