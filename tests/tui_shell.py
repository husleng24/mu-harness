#!/usr/bin/env python3
"""Run real user processes without creating model actions or sending drafts."""
import re
import sys
import tempfile
import time
from pathlib import Path
sys.dont_write_bytecode = True
from tui_layout import frame
from tui_pty import Terminal
from tui_session import composer


def review(term, command):
    mark = len(term.data)
    term.send(command.encode() + b'\r')
    deadline = time.monotonic() + 6
    while True:
        found = re.search(rb'run shell [a-f0-9]{16}', term.data[mark:])
        if found:
            assert b'USER SHELL REVIEW' in term.data[mark:]
            return found.group(0)
        term.pump()
        assert term.status is None and time.monotonic() < deadline, term.data[-1500:]


def run(term, command, expect):
    response = review(term, command)
    mark = len(term.data)
    term.send(response + b'\r')
    term.wait(expect, mark)
    return term.data[mark:]


def commands(root):
    term = Terminal(root, ['--allow-exec'], no_color=True)
    try:
        term.send(b'\x1b[200~!!touch forbidden\r\x1b[201~')
        term.wait(b'Pasted text only')
        assert not (root / 'forbidden').exists() and b'run shell' not in term.data
        challenge = review(term, '\x15!!touch forbidden')
        term.send(b'\x1b[200~' + challenge + b'\r\x1b[201~')
        term.wait(b'Paste rejected')
        term.send(b'\r')
        term.wait(b'Shell declined')
        assert not (root / 'forbidden').exists()
        fresh = review(term, '\x15!!touch forbidden')
        assert fresh != challenge
        mark = len(term.data)
        term.send(challenge + b'\r')
        term.wait(b'Shell declined', mark)
        assert not (root / 'forbidden').exists()
        visible = run(term, "\x15" + r"!!printf 'local-%d\033[2J' 42; exit 3", b'local-42')
        assert b'local-42\x1b[2J' not in visible and b'"exit_code":3' in visible
        assert b'COMPLETED' not in term.data and b'Run 1' not in term.data
        term.send(b'\x10')
        term.wait(b'No further input recall')
        run(term, '!printf "share-%s" yes', b'share-yes')
        term.send(b'!touch forbidden\r')
        term.wait(b'Shell result pending')
        assert not (root / 'forbidden').exists()
        term.send(b'\x15/shell 1\r')
        frame(term, 30, 100, lambda s: 'local-42' in s and 'local only' in s)
        term.send(b'/shell clear\r')
        term.wait(b'Local shell history cleared')
        assert b'Run 1' not in term.data
        challenge = review(term, '!exec sleep 10')
        term.send(challenge + b'\r')
        term.sleep_child()
        term.send(b'WAITING\r')
        term.wait(b'Shell running')
        term.send(b'\x1b')
        term.wait(b'"cancelled":true')
        text = frame(term, 30, 100, lambda s: composer(s)[1] == ['WAITING'])
        assert 'Run 1' not in text and 'ATTACH SHELL' not in text and 'local only' in text
        term.send(b'\x15/new\r/shell\r')
        term.wait(b'No local shell history')
        term.send(b'\x04'); term.finish()
    finally:
        term.close()


def bounded(root):
    term = Terminal(root, ['--allow-exec', '--command-timeout-ms', '300'], no_color=True)
    try:
        run(term, '!!exec sleep 10', b'"timed_out":true')
        run(term, '!!yes x | head -c 200000', b'"stdout_truncated":true')
        for i in range(14):
            run(term, f'!!printf slot-%d {i}', f'slot-{i}'.encode())
        term.send(b'!!touch forbidden\r')
        term.wait(b'Shell history full')
        assert not (root / 'forbidden').exists()
        term.send(b'\x04'); term.finish()
    finally:
        term.close()


def exit_running(root, command):
    term = Terminal(root, ['--allow-exec'])
    try:
        response = review(term, '!!exec sleep 10')
        term.send(response + b'\r')
        term.sleep_child()
        term.send(command); term.finish()
    finally:
        term.close()


def provider(home):
    from tui_login import prompt, returned
    root = home / "project"
    root.mkdir()
    term = Terminal(root, home=home, arguments=["--model", "gpt-6.3-astra", "--allow-exec"], no_color=True)
    try:
        prompt(term)
        returned(term, b'Signed in to Codex')
        run(term, '!!printf LOCAL_%s ONLY', b'LOCAL_ONLY')
        for num, value in enumerate(('A', 'B'), 1):
            (root / "value").write_text(value)
            run(term, '!printf "token-%s" "$(cat value)"; exit 7 # PRIVATE_SCRIPT', b'ATTACH SHELL')
            if num == 1:
                term.send(b'/model codex invalid\r')
                term.wait(b'Use /new')
                assert b'Run 1' not in term.data
            mark = len(term.data)
            term.send(b'SHELL-CHECK read\r')
            term.wait(f'FROM_{value}'.encode(), mark)
            term.wait(f'COMPLETED   Run {num}'.encode(), mark)
        run(term, '!!printf LOCAL_%s ONLY', b'LOCAL_ONLY')
        response = review(term, '!printf LOCAL_%s ONLY; exec sleep 10')
        term.send(response + b'\r')
        term.sleep_child()
        term.send(b'\x1b')
        term.wait(b'"cancelled":true')
        term.send(b'/queue add SHELL-CHECK followup\r')
        term.wait(b'NO_SHELL_REPORT')
        term.wait(b'COMPLETED   Run 3')
        run(term, '!printf DROP_ON_%s RESET', b'ATTACH SHELL')
        mark = len(term.data)
        term.send(b'/new\rSHELL-CHECK reset\r')
        term.wait(b'NO_SHELL_REPORT', mark)
        term.wait(b'COMPLETED   Run 4', mark)
        term.send(b'\x04'); term.finish()
    finally:
        term.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='mu-shell-') as directory:
        if '--provider' in sys.argv:
            provider(Path(directory))
        else:
            commands(Path(directory))
            bounded(Path(directory))
            for command in (b'\x04', b'/quit\r'):
                exit_running(Path(directory), command)
    print('tui_shell: fresh approvals, paste isolation, cleanup, timeout and bounded results passed')
