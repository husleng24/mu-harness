"""Edit one restricted task before any controller contact or approval."""
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
from tui_pty import Terminal


def arguments(root, initial=None):
    args = ["tui", "--runtime", "restricted", "--deployment", str(root),
            "--manifest", str(root / "inputs.json"), "--provider", "stdio",
            "--model", "fixture", "--workspace", str(root / "work"),
            "--allow-read", "--requests", "1"]
    if initial is not None:
        args += ["--", initial]
    return args


def open_editor(root, initial=None, dimensions=(30, 100)):
    return Terminal(root / "work", ready=False, arguments=arguments(root, initial), dimensions=dimensions)


def check():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        (root / "work").mkdir()
        (root / "inputs.json").write_text("{}")
        # This controller records the handoff and declines to perform work.
        (root / "client.py").write_text(
            "import sys\nfrom pathlib import Path\n"
            "Path(__file__).with_name('task').write_bytes(sys.argv[-1].encode('utf-8'))\n"
            "print('?review task', flush=True)\n"
            "if sys.stdin.readline() != 'no\\n': raise SystemExit(1)\n"
            "print('!declined\\n=closed', flush=True)\n")
        task = root / "task"
        bad_locale = subprocess.run([sys.argv[1], *arguments(root)], env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
                                    capture_output=True, timeout=5)
        assert bad_locale.returncode == 1 and b"UTF-8" in bad_locale.stderr, bad_locale
        assert not task.exists()
        help_text = subprocess.check_output([sys.argv[1], "--help"], stderr=subprocess.STDOUT,
                                            env={"PATH": "/usr/bin:/bin"}, timeout=5)
        assert b"mu tui --runtime restricted" in help_text
        ui = open_editor(root)
        try:
            ui.wait(b"Restricted task")
            ui.send(b"\r")
            ui.wait(b"Enter a task")
            ui.send(b"\x1b[200~" + "检查\r文档".encode() + b"\x1b[201~")
            ui.wait(b"Pasted")
            assert not task.exists()
            # A queued answer from the editor cannot satisfy the later prompt.
            ui.send(b"\ryes\r")
            ui.wait(b"Type yes")
            assert task.read_bytes() == "检查\n文档".encode()
            assert ui.data.index(b"\x1b[?1049l") < ui.data.index(b"Type yes")
            ui.send(b"no\r")
            ui.finish()
            assert b"declined" in ui.data
        finally:
            ui.close()
        task.unlink()

        for forced in (False, True):
            ui = open_editor(root, "original", (8, 38))
            try:
                ui.wait(b"Window too small")
                if forced:
                    # Stop the editor so resize can overtake already queued input.
                    # Neither text nor Enter typed in the small window may reach review.
                    os.kill(ui.pid, signal.SIGSTOP)
                    pid, state = os.waitpid(ui.pid, os.WUNTRACED)
                    assert pid == ui.pid and os.WIFSTOPPED(state)
                    try:
                        ui.send(b"x\r")
                        ui.resize(30, 100)
                    finally:
                        os.kill(ui.pid, signal.SIGCONT)
                else:
                    ui.send(b"\r")
                    ui.resize(30, 100)
                ui.wait(b"Restricted task")
                ui.wait(b"original")
                ui.send(b"\x7f!\r")
                ui.wait(b"Type yes")
                assert task.read_bytes() == b"origina!"
                ui.send(b"no\r")
                ui.finish()
            finally:
                ui.close()
            task.unlink()

        ui = open_editor(root, "keep this")
        try:
            ui.wait(b"Restricted task")
            ui.send(b"\x1b[200~bad\x03\r\x1b[201~")
            ui.wait(b"Paste rejected")
            ui.send(b"\x1b")
            ui.finish(130)
            assert not task.exists()
        finally:
            ui.close()


if __name__ == "__main__":
    check()
