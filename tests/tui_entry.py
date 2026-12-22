#!/usr/bin/env python3
"""Offline startup and settings acceptance through the production terminal UI."""
import ctypes
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
from tui_pty import BINARY, Terminal
from tui_layout import frame


def no_open(fd):
    try:
        data = os.read(fd, 4096)
    except BlockingIOError:
        return
    raise AssertionError(("workspace rules opened before an accepted submission", data))


def startup_and_consent(workspace, home):
    rules = workspace / "AGENTS.md"
    rules.write_text("ENTRY_RULES_ONLY_AFTER_SUBMIT\n")
    (workspace / "value").write_text("ENTRY_ACTUAL_FEEDBACK\n")
    libc = ctypes.CDLL(None, use_errno=True)
    libc.inotify_init1.argtypes = [ctypes.c_int]
    libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
    monitor = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    assert monitor >= 0 and libc.inotify_add_watch(monitor, os.fsencode(rules), 0x20) >= 0
    try:
        terminal = Terminal(workspace, arguments=[], home=home)
        try:
            terminal.wait(b"/model PROVIDER MODEL")
            terminal.wait(str(workspace).encode())
            assert b'write: ask   exec: ask' in terminal.data, 'TUI must ask before writes and execution by default'
            assert b"RUNNING" not in terminal.data
            assert not (home / ".mu").exists(), "startup wrote user data"
            terminal.send(b"/status\r")
            terminal.wait(b"Session settings")
            terminal.wait(b"native append; no automatic compaction")
            terminal.wait(b"128 records / 524288 bytes")
            assert b"Read/send: this process" in terminal.data
            no_open(monitor)
            terminal.send(b"/quit\r")
            terminal.finish()
        finally:
            terminal.close()
        terminal = Terminal(workspace, arguments=["--demo"], home=home)
        try:
            terminal.send(b"/permissions none\r/new\rread value\r")
            terminal.wait(b"Read/send not allowed")
            no_open(monitor)
            assert b"RUNNING" not in terminal.data and b"ENTRY_ACTUAL_FEEDBACK" not in terminal.data
            terminal.send(b"\x15/permissions read\r")
            terminal.wait(b"Read/send: this process   write: off   exec: off")
            no_open(monitor)
            terminal.send(b"read value\r")
            terminal.wait(b"ENTRY_ACTUAL_FEEDBACK")
            terminal.wait(b"COMPLETED")
            assert os.read(monitor, 4096), "explicitly restored read access did not load rules"
            terminal.send(b"/quit\r")
            terminal.finish()
        finally:
            terminal.close()
        terminal = Terminal(workspace, arguments=["--demo"], home=home)
        try:
            no_open(monitor)
            terminal.send(b"read value\r")
            terminal.wait(b"ENTRY_ACTUAL_FEEDBACK")
            terminal.wait(b"COMPLETED")
            assert os.read(monitor, 4096), "task did not open root rules"
            terminal.send(b"/permissions write off\r")
            terminal.wait(b"Use /new after cleanup")
            terminal.send(b"/new\r")
            terminal.wait(b"New empty session")
            mark = len(terminal.data)
            terminal.send(b"write must-not-exist denied\r")
            terminal.approval(2, mark)
            assert not (workspace / "must-not-exist").exists()
            terminal.send(b"\r")
            terminal.wait(b"REFUSED", mark)
            assert not (workspace / "must-not-exist").exists()
            mark = len(terminal.data)
            terminal.send(b'/new\rwait\r')
            terminal.approval(3, mark)
            terminal.send(b'\r'); terminal.wait(b'REFUSED', mark)
            # With one capability off the tool is registered but denied. With
            # both off the read-only adapter rejects the tool before policy.
            for commands, expected in ((b'exec off\rwait', b'REFUSED'),
                                       (b'exec on\r/permissions write off\rwrite must-not-exist disabled', b'REFUSED'),
                                       (b'exec off\rwrite must-not-exist disabled', b'invalid tool or arguments')):
                mark = len(terminal.data)
                terminal.send(b'/new\r/permissions ' + commands + b'\r')
                terminal.wait(expected, mark)
                assert b'APPROVAL' not in terminal.data[mark:]
                assert not (workspace / 'must-not-exist').exists()
            terminal.send(b"/quit\r")
            terminal.finish()
        finally:
            terminal.close()
    finally:
        os.close(monitor)


def persistence(workspace, home):
    terminal = Terminal(workspace, arguments=["tui"], home=home)
    try:
        terminal.send(b"/model\r")
        page = frame(terminal, 30, 100, lambda s: ('▸ ' in s and '─ Model   ' in s) or 'Compiled providers: none' in s)
        match = re.search(r"(?:─ Model   (?:[^\n]*\[)?|Compiled providers: )([a-z]+)", page)
        assert match, page
        provider = match.group(1)
        if provider != 'none':
            terminal.send(b'\x1b'); terminal.wait(b'Selection cancelled')
        else:
            terminal.wait(b'Choose /model')
        terminal.send(b"/quit\r")
        terminal.finish()
    finally:
        terminal.close()
    if provider != "none":
        terminal = Terminal(workspace, arguments=["--requests", "10", "--steps", "32"], home=home)
        try:
            terminal.send(f"/model {provider} fixture-id\r".encode())
            terminal.wait(b"Model selected for this process")
            assert f'{provider} / fixture-id'.encode() in terminal.data
            assert b'Ready to start' in terminal.data and b'RUNNING' not in terminal.data
            terminal.send(b"/settings save\r")
            terminal.wait(b"Settings saved:")
            saved = home / ".mu" / "settings.json"
            value = json.loads(saved.read_text())
            assert value == {"version": 1, "provider": provider, "model": "fixture-id", "requests": 10, "steps": 32}
            assert saved.stat().st_mode & 0o777 == 0o600
            terminal.send(b"/permissions none\r")
            terminal.wait(b"Read/send: not allowed   write: off   exec: off")
            terminal.send(b"/quit\r")
            terminal.finish()
        finally:
            terminal.close()
        for args, model, requests in (([], b"fixture-id", b"10"), (["--model", "override-id", "--requests", "12"], b"override-id", b"12")):
            terminal = Terminal(workspace, arguments=args, home=home)
            try:
                terminal.wait(model)
                terminal.wait(b"Read/send: this process   write: ask   exec: ask")
                terminal.wait(b"Ready to start")
                terminal.wait(requests + b" requests per session   32 steps per Run")
                terminal.send(b"/quit\r")
                terminal.finish()
            finally:
                terminal.close()
        assert json.loads(saved.read_text()) == value, "CLI override persisted without explicit save"
    else:
        assert not (home / ".mu").exists()
    directory = home / ".mu"
    directory.mkdir(mode=0o700, exist_ok=True)
    saved = directory / "settings.json"
    saved.write_text('{"version":1,"provider":"not-built","model":"do-not-fallback"}')
    saved.chmod(0o600)
    terminal = Terminal(workspace, arguments=[], home=home)
    try:
        terminal.wait(b"not-built / do-not-fallback [unavailable in this build]")
        terminal.send(b"/status\r")
        terminal.wait(b"Effective configuration")
        assert b"request cap inactive" in terminal.data and b"HTTP attempts:" not in terminal.data
        terminal.send(b"do not send\r")
        terminal.wait(b"Provider unavailable in this build")
        assert b"RUNNING" not in terminal.data and not (directory / ".lock").exists()
        terminal.send(b"\x15/quit\r")
        terminal.finish()
    finally:
        terminal.close()
    saved.write_text('{"version":1,"allow_read":true}')
    terminal = Terminal(workspace, arguments=[], home=home, ready=False)
    try:
        terminal.finish(1, initialized=False)
        assert b"Invalid settings.json" in terminal.data and b"RUNNING" not in terminal.data
    finally:
        terminal.close()
    # Explicit offline mode never consumes even corrupt production settings.
    terminal = Terminal(workspace, arguments=["tui", "--demo"], home=home)
    try:
        terminal.wait(b"OFFLINE DEMO")
        terminal.send(b"/quit\r")
        terminal.finish()
    finally:
        terminal.close()


def main():
    with tempfile.TemporaryDirectory(prefix="mu-entry-pty-") as root:
        home = Path(root) / "home"
        workspace = Path(root) / "project"
        home.mkdir()
        workspace.mkdir()
        # Project-local settings are not a source of identity, defaults or consent.
        (workspace / ".mu").mkdir()
        (workspace / ".mu" / "settings.json").write_text("not user settings")
        startup_and_consent(workspace, home)
        env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "LANG": "C.UTF-8", "TERM": "xterm-256color"}
        result = subprocess.run([BINARY], input=b"never-send-this", capture_output=True, env=env,
                                cwd=workspace, timeout=5)
        assert result.returncode != 0 and b"mu run" in result.stderr and not result.stdout
        assert b"never-send-this" not in result.stderr and not (home / ".mu").exists()
        for args in (["--help"], ["tui", "--help"]):
            result = subprocess.run([BINARY, *args], capture_output=True, env=env, timeout=5)
            assert result.returncode == 0 and b"mu [tui]" in result.stderr
            assert b"TUI defaults: read/send on" in result.stderr
            reader, writer = os.pipe()
            os.close(reader)
            try:
                flags = fcntl.fcntl(writer, fcntl.F_GETFL)
                result = subprocess.run([BINARY, *args], stderr=writer, env=env, timeout=5)
                assert result.returncode == 1 and fcntl.fcntl(writer, fcntl.F_GETFL) == flags
            finally:
                os.close(writer)
        nested = workspace / "nested"
        nested.mkdir()
        (nested / "value").write_text("EXPLICIT_WORKSPACE_RESULT\n")
        terminal = Terminal(workspace, arguments=["tui", "--demo", "-C", "nested", "--allow-read"], home=home)
        try:
            terminal.wait(str(nested).encode())
            terminal.send(b"read value\r")
            terminal.wait(b"EXPLICIT_WORKSPACE_RESULT")
            terminal.wait(b"COMPLETED")
            terminal.send(b"/quit\r")
            terminal.finish()
        finally:
            terminal.close()
        persistence(workspace, home)
    print("tui_entry: default access, no rule access before submission, revocation, settings and per-action approval passed")


if __name__ == "__main__":
    main()
