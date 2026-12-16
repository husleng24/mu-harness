#!/usr/bin/env python3
"""Offline production frontend/PTY tests; no model, credentials or network."""
import errno
import fcntl
import os
from pathlib import Path
import re
import select
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time

BINARY = os.path.abspath(sys.argv[1])
DARWIN = sys.platform == "darwin"
if DARWIN:
    # The default /var/folders path starts at a symlink. Create fixtures
    # under its real name so deliberate symlink inputs still test rejection.
    tempfile.tempdir = os.path.realpath(tempfile.gettempdir())


def reaped(child):
    if DARWIN:
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            return True
        return False
    return not Path(f"/proc/{child}").exists()


class Terminal:
    def __init__(self, workspace, extra=(), binary=BINARY, term="xterm-256color", ready=True,
                 dimensions=(30, 100), paused=False, write_mode=None, arguments=None, home=None, no_color=False):
        self.master, self.slave = os.openpty()
        if DARWIN:
            # Darwin adds a persistent written flag to F_GETFL after the
            # first write. Establish that baseline before saving all flags.
            assert os.write(self.slave, b".") == 1 and os.read(self.master, 1) == b"."
        os.set_blocking(self.master, False)
        self.resize(*dimensions)
        if paused:
            termios.tcflow(self.slave, termios.TCOOFF)
        self.saved = termios.tcgetattr(self.slave)
        self.flags = fcntl.fcntl(self.slave, fcntl.F_GETFL)
        self.data = b""
        self.status = None
        self.children = set()
        self.pid = os.fork()
        if self.pid == 0:
            os.close(self.master)
            os.setsid()
            fcntl.ioctl(self.slave, termios.TIOCSCTTY, 0)
            for fd in (0, 1, 2):
                os.dup2(self.slave, fd)
            if self.slave > 2:
                os.close(self.slave)
            env = {"PATH": "/usr/bin:/bin", "HOME": str(home or workspace), "LANG": "C.UTF-8", "TERM": term}
            os.chdir(workspace)
            # Keep sanitizer options, never service credentials or user configuration.
            for key in ("ASAN_OPTIONS", "UBSAN_OPTIONS"):
                if key in os.environ:
                    env[key] = os.environ[key]
            if no_color:
                env['NO_COLOR'] = '1'
            if write_mode is not None:
                env["MU_TEST_WRITE"] = write_mode
            args = arguments if arguments is not None else ["tui", "--demo", "--workspace", str(workspace), "--allow-read", *extra]
            os.execve(binary, [binary, *args], env)
        try:
            if ready:
                self.wait(b"READY")
        except BaseException:
            self.close()
            raise

    def resize(self, rows, columns):
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))

    def pump(self, timeout=0.02):
        if self.master < 0:
            time.sleep(timeout)
        elif select.select([self.master], [], [], timeout)[0]:
            try:
                self.data += os.read(self.master, 65536)
            except OSError as error:
                if error.errno not in (errno.EIO, errno.EAGAIN):
                    raise
        if self.status is None:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                self.status = os.waitstatus_to_exitcode(status)

    def wait(self, text, start=0, timeout=8):
        deadline = time.monotonic() + timeout
        while text not in self.data[start:]:
            self.pump()
            if self.status is not None or time.monotonic() >= deadline:
                raise AssertionError((text, self.status, repr(self.data[-5000:])))
        return len(self.data)

    def send(self, data):
        deadline = time.monotonic() + 8
        while data:
            self.pump(0)
            assert self.status is None and time.monotonic() < deadline, ("input stalled", self.status)
            if not select.select([], [self.master], [], 0.02)[1]:
                continue
            try:
                size = os.write(self.master, data)
            except BlockingIOError:
                continue
            assert size > 0
            data = data[size:]

    def command(self, text, expected):
        start = len(self.data)
        self.send(text.encode() + b"\r")
        self.wait(expected.encode(), start, timeout=4)

    def approval(self, run_id=1, start=0):
        expression = re.compile(rb"yes " + str(run_id).encode() + rb":(\d+) ([a-f0-9]{16})")
        deadline = time.monotonic() + 8
        while True:
            found = expression.search(self.data[start:])
            if found:
                return found.group(0)
            self.pump()
            if self.status is not None or time.monotonic() >= deadline:
                raise AssertionError(("approval", self.status, repr(self.data[-5000:])))

    def sleep_child(self):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if DARWIN:
                result = subprocess.run(["/usr/bin/pgrep", "-P", str(self.pid), "-x", "sleep"],
                                        capture_output=True, timeout=2)
                assert result.returncode in (0, 1), result.stderr
                if result.returncode == 0:
                    child = int(result.stdout)
                    self.children.add(child)
                    return child
                self.pump()
                continue
            for path in Path(f"/proc/{self.pid}/task").glob("*/children"):
                try:
                    children = path.read_text().split()
                    for value in children:
                        child = int(value)
                        command = Path(f"/proc/{child}/cmdline").read_bytes()
                        if command.startswith(b"sleep\0"):
                            self.children.add(child)
                            return child
                except FileNotFoundError:
                    pass
            self.pump()
        raise AssertionError("real sleep child was never started")

    def assert_restored(self):
        # Darwin revokes slave ioctls at session-leader exit. The master
        # reports the same terminal state and the slave still owns its flags.
        assert termios.tcgetattr(self.master if DARWIN else self.slave) == self.saved, "termios not restored"
        assert fcntl.fcntl(self.slave, fcntl.F_GETFL) == self.flags, "fd flags not restored"

    def finish(self, expected=0, initialized=True):
        deadline = time.monotonic() + 10
        while self.status is None and time.monotonic() < deadline:
            self.pump()
        assert self.status == expected, (self.status, repr(self.data[-3000:]))
        # waitpid can win the race with the last PTY read. Drain already
        # buffered output before checking the terminal restoration sequence.
        while self.master >= 0 and time.monotonic() < deadline:
            size = len(self.data)
            self.pump(0)
            if len(self.data) == size:
                break
        self.assert_restored()
        if initialized:
            assert b"\x1b[?2004h" in self.data and b"\x1b[?2004l" in self.data
        for child in self.children:
            assert reaped(child), "managed process was not reaped"

    def close(self):
        if self.status is None:
            os.kill(self.pid, signal.SIGTERM)
            deadline = time.monotonic() + 3
            while self.status is None and time.monotonic() < deadline:
                self.pump()
            if self.status is None:
                os.kill(self.pid, signal.SIGKILL)
                os.waitpid(self.pid, 0)
        if self.master >= 0:
            os.close(self.master)
        os.close(self.slave)


def read_and_paste(workspace):
    (workspace / "value").write_text("REAL_RESULT_7\n")
    terminal = Terminal(workspace)
    try:
        terminal.send(b"/unknown\r")
        terminal.wait(b"Unknown slash command")
        terminal.send(b"/permissions exec off\r!touch should-not-exist\r")
        terminal.wait(b"Shell disabled")
        assert b"run shell " not in terminal.data
        assert not (workspace / "should-not-exist").exists() and b"RUNNING" not in terminal.data
        terminal.send(b"\x15/help\x1b[200~" + b"x" * 16385 + b"\x1b[201~")
        terminal.wait(b"Paste rejected")
        terminal.send(b"\r")
        assert b"RUNNING" not in terminal.data
        terminal.send(b"\x1b[200~read value\x1b[201~")
        # Assert the no-auto-submit instruction, independently of how a backend
        # chooses its physical-screen differences.
        terminal.wait(b"press Enter separately to submit")
        assert b"RUNNING" not in terminal.data and b"REAL_RESULT_7" not in terminal.data
        terminal.send(b"\r")
        terminal.wait(b"REAL_RESULT_7")
        terminal.wait(b"COMPLETED")
        mark = len(terminal.data)
        terminal.send(b"/clear\r")
        terminal.send(b"/new\r")
        terminal.wait(b"READY", mark)
        (workspace / "value").write_text("REAL_RESULT_9\n")
        terminal.send(b"read value\r")
        terminal.wait(b"REAL_RESULT_9", mark)
        terminal.wait(b"COMPLETED", mark)
        terminal.resize(6, 30)
        terminal.wait(b"Window too small")
        terminal.resize(30, 100)
        terminal.send(b"\x04")
        terminal.finish()
    finally:
        terminal.close()


def authorization(workspace):
    terminal = Terminal(workspace, ["--allow-write"])
    try:
        terminal.send(b"write denied cannot-run\ryes 1:2\r")
        challenge = terminal.approval()
        assert not (workspace / "denied").exists()
        mark = len(terminal.data)
        terminal.send(b"\x1b[200~" + challenge + b"\r\x1b[201~")
        terminal.wait(b"Paste rejected", mark)
        assert not (workspace / "denied").exists()
        terminal.send(b"\r")
        terminal.wait(b"REFUSED")
        assert not (workspace / "denied").exists()
        mark = len(terminal.data)
        # Typeahead remains a draft, not an approval or queued task. Clear that
        # preserved draft explicitly before issuing the next slash command.
        terminal.send(b"\x15/new\r")
        terminal.wait(b"New empty session", mark)
        # Unicode and a pasted newline become one tool argument, not two submissions.
        terminal.send(b"\x1b[200~" + "write created 你好\nsecond".encode() + b"\x1b[201~")
        terminal.wait(b"press Enter separately to submit", mark)
        terminal.send(b"\r")
        new_challenge = terminal.approval(2, mark)
        assert new_challenge != challenge and not (workspace / "created").exists()
        mark = len(terminal.data)
        terminal.resize(16, 40)
        terminal.wait(b"Approve exactly", mark)
        terminal.wait(new_challenge, mark)
        terminal.resize(30, 100)
        terminal.send(new_challenge + b"\r")
        terminal.wait(b"COMPLETED", mark)
        assert (workspace / "created").read_text() == "你好\nsecond"
        terminal.send(b"/quit\r")
        terminal.finish()
    finally:
        terminal.close()


def cancellation(workspace):
    terminal = Terminal(workspace, ["--allow-exec"])
    try:
        terminal.send(b"wait\r")
        terminal.send(terminal.approval() + b"\r")
        terminal.sleep_child()
        terminal.send(b"\x1b")
        # Assert final cancellation semantics, not a rendering algorithm's
        # choice of byte ranges to redraw.
        terminal.wait(b"side effects may remain")
        assert b"UNCOMMITTED DIAGNOSTICS" in terminal.data and b"signal 15" in terminal.data
        mark = len(terminal.data)
        terminal.send(b"/tools raw\r")
        terminal.wait(b'Tools: raw', mark)
        terminal.wait(b'"cancelled":true', mark)
        terminal.send(b"/tools compact\r")
        terminal.wait(b'Tools: compact', mark)
        terminal.send(b"/clear\r")
        terminal.wait(b"Display cleared")
        mark = len(terminal.data)
        terminal.resize(21, 70)
        terminal.wait(b"Tools: compact", mark)
        assert b"UNCOMMITTED DIAGNOSTICS" not in terminal.data[mark:]
        terminal.send(b"\x04")
        terminal.finish()
    finally:
        terminal.close()
    terminal = Terminal(workspace, ["--allow-write"])
    try:
        terminal.send(b"write stopped no\r")
        terminal.approval()
        os.kill(terminal.pid, signal.SIGTERM)
        terminal.finish(130)
        assert not (workspace / "stopped").exists()
    finally:
        terminal.close()


def output_backpressure(workspace):
    terminal = Terminal(workspace)
    stopped = False
    try:
        # Stop the actual TTY output driver, not a fake refresh callback. Wait
        # for CPU progress to establish that the queued repaint was attempted.
        def ticks():
            fields = Path(f"/proc/{terminal.pid}/stat").read_text().rsplit(")", 1)[1].split()
            return int(fields[11]) + int(fields[12])

        before = ticks()
        termios.tcflow(terminal.slave, termios.TCOOFF)
        stopped = True
        terminal.send(b"x")
        deadline = time.monotonic() + 2
        while terminal.status is None and ticks() < before + 2 and time.monotonic() < deadline:
            terminal.pump()
        if terminal.status is None:
            os.kill(terminal.pid, signal.SIGTERM)
        deadline = time.monotonic() + 2
        while terminal.status is None and time.monotonic() < deadline:
            terminal.pump()
        assert terminal.status is not None, "output backpressure blocked SIGTERM cancellation"
        assert terminal.status in (1, 130), terminal.status
        terminal.assert_restored()
    finally:
        if stopped:
            termios.tcflow(terminal.slave, termios.TCOON)
        # Always unblock and reap the prototype after a failed regression; do
        # not leave a spinning process or an altered terminal behind.
        terminal.close()


def bounded_exit(terminal, seconds=2):
    deadline = time.monotonic() + seconds
    while terminal.status is None and time.monotonic() < deadline:
        terminal.pump()
    assert terminal.status in (1, 130), ("bounded exit failed", terminal.status)
    for child in terminal.children:
        assert reaped(child), "managed process survived terminal failure"


def terminal_boundaries(workspace):
    for term in ("xterm", "screen", "screen-256color", "tmux", "tmux-256color"):
        terminal = Terminal(workspace, term=term)
        try:
            terminal.send(b"\x04")
            terminal.finish()
        finally:
            terminal.close()
    for dimensions in ((257, 100), (64, 513), (65, 512), (0, 100)):
        terminal = Terminal(workspace, dimensions=dimensions, ready=False)
        try:
            terminal.finish(1, initialized=False)
        finally:
            terminal.close()
    terminal = Terminal(workspace, dimensions=(64, 512))
    try:
        terminal.resize(256, 128)
        terminal.send(b"\x04")
        terminal.finish()
    finally:
        terminal.close()
    terminal = Terminal(workspace)
    try:
        terminal.resize(65, 512)
        terminal.finish(1)
    finally:
        terminal.close()
    terminal = Terminal(workspace, binary=os.path.abspath(sys.argv[2]), write_mode="short")
    try:
        terminal.send(b"read value\r")
        terminal.wait(b"REAL_RESULT_9")
        terminal.wait(b"COMPLETED")
        mark = len(terminal.data)
        terminal.send(b"\x1b[200~read value\x1b[201~")
        terminal.wait(b"press Enter separately to submit", mark)
        assert b"RUNNING" not in terminal.data[mark:]
        terminal.send(b"\r")
        terminal.wait(b"COMPLETED   Run 2", mark)
        terminal.send(b"\x04")
        terminal.finish()
    finally:
        terminal.close()
    terminal = Terminal(workspace, term="xterm-kitty", binary=os.path.abspath(sys.argv[2]), write_mode="short")
    try:
        terminal.send(b"\x16")
        terminal.wait(b"\x1b]5522;type=read:id=")
        terminal.send(b"\x1b[200~x")
        terminal.wait(b"PNG clipboard timed out", timeout=3)
        terminal.send(b"\x1b[201~")
        terminal.wait(b"Paste rejected")
        assert b"RUNNING" not in terminal.data
        terminal.send(b"\x04")
        terminal.finish()
    finally:
        terminal.close()
    terminal = Terminal(workspace, binary=os.path.abspath(sys.argv[2]), write_mode="cancel")
    try:
        terminal.send(b"x")
        terminal.finish(130)
    finally:
        terminal.close()
    terminal = Terminal(workspace, binary=os.path.abspath(sys.argv[2]), write_mode="cancel-open", ready=False)
    try:
        terminal.finish(130, initialized=False)
    finally:
        terminal.close()
    # Initialization and repaint must also fail on deadline without a signal.
    for initial in (True, False):
        terminal = Terminal(workspace, ready=not initial, paused=initial)
        try:
            if not initial:
                termios.tcflow(terminal.slave, termios.TCOOFF)
                terminal.send(b"x")
            bounded_exit(terminal)
            assert terminal.status == 1
            terminal.assert_restored()
        finally:
            termios.tcflow(terminal.slave, termios.TCOON)
            terminal.close()
    for failure in ("backpressure", "disconnect", "job-stop"):
        terminal = Terminal(workspace, ["--allow-exec"])
        try:
            terminal.send(b"wait\r")
            terminal.send(terminal.approval() + b"\r")
            terminal.sleep_child()
            if failure == "disconnect":
                os.close(terminal.master)
                terminal.master = -1
            elif failure == "backpressure":
                termios.tcflow(terminal.slave, termios.TCOOFF)
                terminal.send(b"x")
                time.sleep(0.1)
                os.kill(terminal.pid, signal.SIGTERM)
            else:
                os.kill(terminal.pid, signal.SIGTSTP)
            bounded_exit(terminal)
            if failure != "disconnect":
                terminal.assert_restored()
        finally:
            if failure == "backpressure":
                termios.tcflow(terminal.slave, termios.TCOON)
            terminal.close()


def fragmented_input(workspace):
    terminal = Terminal(workspace)
    try:
        # Include a lone-ESC timeout before the rest of the paste marker. No
        # marker split may convert an embedded Enter into model submission.
        for fragment in (b"\x1b", b"[", b"20", b"0~read value\r", b"\x1b[2", b"01~"):
            terminal.send(fragment)
            until = time.monotonic() + 0.12
            while time.monotonic() < until:
                terminal.pump()
        terminal.wait(b"press Enter separately to submit")
        assert b"RUNNING" not in terminal.data and b"REAL_RESULT_9" not in terminal.data
        terminal.send(b"\x15read value\r")
        terminal.wait(b"REAL_RESULT_9")
        terminal.wait(b"COMPLETED")
        terminal.send(b"\x04")
        terminal.finish()
    finally:
        terminal.close()
    for malformed in (b"\x1b[20", b"\x1b[" + b"1" * 64, b"\xc2\r"):
        terminal = Terminal(workspace)
        try:
            terminal.send(malformed)
            terminal.finish(1)
            assert b"RUNNING" not in terminal.data
        finally:
            terminal.close()


def exit_before_read(workspace):
    terminal = Terminal(workspace)
    try:
        terminal.send(b"/quit\r")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            pid, status = os.waitpid(terminal.pid, os.WNOHANG)
            if pid:
                terminal.status = os.waitstatus_to_exitcode(status)
                break
            time.sleep(0.005)
        assert terminal.status == 0 and b"\x1b[?2004l" not in terminal.data
        terminal.finish()
    finally:
        terminal.close()


def main():
    with tempfile.TemporaryDirectory(prefix="mu-tui-pty-") as root:
        workspace = Path(root)
        env = {"PATH": "/usr/bin:/bin", "HOME": root, "LANG": "C.UTF-8", "TERM": "xterm-256color"}
        result = subprocess.run([BINARY, "tui", "--demo", "--workspace", root, "--allow-read"],
                                env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
        assert result.returncode == 1 and b"foreground TTY" in result.stderr and not result.stdout
        for term in ("dumb", "mu-nonexistent-term"):
            terminal = Terminal(workspace, term=term, ready=False)
            try:
                terminal.finish(1, initialized=False)
            finally:
                terminal.close()
        exit_before_read(workspace)
        read_and_paste(workspace)
        authorization(workspace)
        cancellation(workspace)
        terminal = Terminal(workspace, binary=os.path.abspath(sys.argv[2]))
        try:
            terminal.send(b"x")
            terminal.finish(1)
            assert b"Terminal rendering failed" in terminal.data
        finally:
            terminal.close()
        output_backpressure(workspace)
        terminal_boundaries(workspace)
        fragmented_input(workspace)
    print("tui_pty: real frontend, Unicode/paste, actual tool feedback/authorization, in-flight cancel, resize and terminal restoration passed")


if __name__ == "__main__":
    main()
