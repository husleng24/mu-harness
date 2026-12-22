#!/usr/bin/env python3
"""Sign-in chooser on the real binary; only the link-time fixture may confirm."""
import json
import os
import re
import signal
import sys
import tempfile
import termios
from pathlib import Path
sys.dont_write_bytecode = True
from tui_layout import frame
from tui_pty import Terminal
from tui_session import composer


def chooser(root):
    term = Terminal(root, arguments=[], dimensions=(10, 40), no_color=True)
    try:
        term.send(b'/log\t')
        frame(term, 10, 40, lambda s: composer(s)[1] == ['/login'])
        term.send(b'\r')
        page = frame(term, 10, 40, lambda s: '▸ Device code' in s)
        assert 'Sign in to Codex' in page and 'Browser' in page and 'Esc' in page
        assert "replaces mu's saved login" in page and '›' not in page
        term.send(b'\x1b[B')
        frame(term, 10, 40, lambda s: '▸ Browser' in s)
        term.send(b'\x1b')
        frame(term, 10, 40, lambda s: '▸' not in s and 'READY' in s)
        assert not (root / '.mu').exists()
        term.send(b'/quit\r'); term.finish()
    finally:
        term.close()
    for args, expected in [(['--demo'], b'Offline demo needs no credentials'),
                           (['--provider', 'not-built'], b'Provider not compiled')]:
        term = Terminal(root, arguments=args)
        try:
            term.send(b'/login\r'); term.wait(expected)
            assert b'Device code' not in term.data and not (root / '.mu').exists()
            term.send(b'\x04'); term.finish()
        finally:
            term.close()


def prompt(term, browser=False):
    start = len(term.data)
    term.send(b'/login\r\r')  # Buffered Enter must not confirm the new selection.
    term.wait('▸ Device code'.encode(), start)
    term.send(b'\x1b[200~\r/quit\r\x1b[201~')
    term.wait(b'Paste rejected', start)
    if browser:
        term.send(b'\x1b[A'); term.wait('▸ Browser'.encode(), start)
    assert b'\x1b[?2004l' not in term.data[start:]
    term.send(b'\r')
    term.wait(b'FULL final redirect' if browser else b'Enter device code: TEST-CODE', start)
    attributes = termios.tcgetattr(term.slave)
    flags = attributes[3]
    assert attributes[6][termios.VQUIT] == b'\0'
    assert flags & termios.ICANON and flags & termios.ISIG and not flags & (termios.ECHO | termios.ECHONL)
    assert b'\x1b[?2004l' in term.data[start:] and b'\x1b[?1049l' not in term.data
    if browser:
        state = re.search(rb'&state=([\w-]+)&', term.data[start:]).group(1)
        return b'http://localhost:1455/auth/callback?code=PRIVATE_MANUAL_CODE&state=' + state


def returned(term, message):
    start = len(term.data)
    term.wait(b'\x1b[?2004h', start)
    term.wait(message, start)
    assert not termios.tcgetattr(term.slave)[3] & (termios.ICANON | termios.ECHO | termios.ISIG)
    assert b'PRIVATE_MANUAL_CODE' not in term.data and b'refresh+one' not in term.data
    assert b'e30.ey' not in term.data and b'STALE_INPUT' not in term.data
    assert b'\x1b[?1049l' not in term.data and term.data.count(b'\x1b[?1049h') == 1


def narrow_browser(root, binary):
    term = Terminal(root, arguments=[], binary=binary, dimensions=(10, 40))
    try:
        term.send(b'/login\r'); term.wait(b'Device code')
        term.send(b'\x1b[B\r'); returned(term, b'Enlarge the terminal')
        assert b'/oauth/authorize' not in term.data and not (root / '.mu' / 'codex.json').exists()
        term.send(b'/quit\r'); term.finish()
    finally:
        term.close()


def handoff_failure(root, binary):
    for fault, diagnostic in [('begin-prompt', b'Cannot prepare sign-in terminal'),
                              ('end-prompt', b'Cannot restore terminal after sign-in')]:
        term = Terminal(root, arguments=[], binary=binary, write_mode=fault)
        try:
            if fault == 'begin-prompt':
                term.send(b'/login\r'); term.wait(b'Device code'); term.send(b'\r')
            else:
                prompt(term, True)
                term.send(b'\x03')
            term.finish(1)
            assert diagnostic in term.data and not (root / '.mu' / 'codex.json').exists()
        finally:
            term.close()


def exhausted_session(root, binary):
    # Only the linked Codex transport can accept this stored fixture. It checks
    # the exact request ordinal, rejects over-budget calls and never uses HTTP.
    term = Terminal(root, arguments=['--model', 'gpt-6.3-astra', '--reasoning-effort', 'high',
                                     '--requests', '2'], binary=binary, dimensions=(42, 100))
    rules = root / 'AGENTS.md'
    try:
        term.send(b'check fixture\r')
        term.wait(b'COMPLETED   Run 1')
        term.send(b'/queue add check again\r/queue add check fixture queued\r')
        page = frame(term, 42, 100, lambda s: 'COMPLETED   Run 2' in s and 'Q1/4 paused' in s)
        assert 'HTTP 2/2' in page and '/new' in page
        term.send(b'/queue\r')
        page = frame(term, 42, 100, lambda s: '↳ 1. check fixture queued' in s)
        assert 'Run 3' not in page and 'Q1/4 paused' in page
        term.send(b'/queue take\r')
        page = frame(term, 42, 100, lambda s: 'Use /new before /queue take' in s)
        assert '↳ 1. check fixture queued' in page and 'Q1/4 paused' in page
        assert composer(page)[1] == ['/queue take']
        term.send(b'\x15')
        # Reading the rules would now fail before the fake transport could
        # notice an extra attempt. Both draft and queued input must survive.
        rules.mkdir()
        term.send(b'my draft\r')
        page = frame(term, 42, 100, lambda s: 'Request limit reached' in s and composer(s)[1] == ['my draft'])
        assert 'COMPLETED   Run 2' in page and 'Q1/4 paused' in page and 'Run 3' not in page
        term.send(b'\x15/status\r')
        # A PTY read can end halfway through the repaint. Wait for every
        # required field, not just the earlier HTTP line of a partial frame.
        page = frame(term, 42, 100, lambda s: 'HTTP attempts: 2/2' in s and
                     'In / Out = session totals' in s and '3700' in s)
        assert 'In / Out = session totals' in page and '3700' in page
        term.send(b'\x10')
        frame(term, 42, 100, lambda s: composer(s)[1] == ['check again'])
        rules.rmdir()
        term.send(b'\x15/new\r/queue take\r')
        frame(term, 42, 100, lambda s: composer(s)[1] == ['check fixture queued'])
        term.send(b'\r')
        page = frame(term, 42, 100, lambda s: 'COMPLETED   Run 3' in s and 'HTTP 1/2' in s)
        assert 'STORED_LOGIN_USED' in page and 'Q1/4' not in page
        term.send(b'check again\r')
        frame(term, 42, 100, lambda s: 'COMPLETED   Run 4' in s and 'HTTP 2/2' in s)
        rules.mkdir()
        term.send(b'no queue\r')
        page = frame(term, 42, 100, lambda s: 'Request limit reached' in s and composer(s)[1] == ['no queue'])
        assert 'COMPLETED   Run 4' in page and 'Run 5' not in page
        term.send(b'\x15/quit\r'); term.finish()
    finally:
        if rules.is_dir():
            rules.rmdir()
        term.close()


def exercise(root, binary, codex):
    term = Terminal(root, arguments=[], binary=binary)
    cache = root / '.mu' / 'codex.json'
    try:
        prompt(term)
        term.send(b'\x03')
        returned(term, b'authentication cancelled')
        assert not cache.exists()
        invalid = prompt(term, True) + b'wrong\r'
        term.send(invalid)
        returned(term, b'invalid authentication response')
        assert not cache.exists()
        prompt(term)
        term.send(b'STALE_INPUT\r/quit\r')
        returned(term, b'Signed in to Codex')
        assert cache.stat().st_mode & 0o777 == 0o600
        assert json.loads(cache.read_text())['refresh_token'] == 'refresh+one&two'
        saved = cache.read_bytes()
        prompt(term, True)
        term.send(b'\x03')
        returned(term, b'authentication cancelled')
        assert cache.read_bytes() == saved
        callback = prompt(term, True)
        term.send(callback + b'\rSTALE_INPUT\r/quit\r')
        returned(term, b'Signed in to Codex')
        assert json.loads(cache.read_text())['refresh_token'] == 'browser-fixture'
        assert b'RUNNING' not in term.data and not (root / '.mu' / 'settings.json').exists()
        term.send(b'\x10'); term.wait(b'No further input recall')
        if codex:
            term.send(b'/model\r'); term.wait('▸ gpt-6.3-astra'.encode())
            term.send(b'\r'); term.wait(b'Thinking   gpt-6.3-astra')
            term.send(b'\x1b[B' * 3 + b'\r'); term.wait(b'Thinking: high')
            assert b'RUNNING' not in term.data
            term.send(b'check fixture\r'); term.wait(b'STORED_LOGIN_USED'); term.wait(b'COMPLETED')
            page = frame(term, 30, 100, lambda s: 'Ctx 1250 used   ~270750 left   In 1200   Out 50' in s.splitlines()[-2])
            assert 'gpt-6.3-astra' in page.splitlines()[0] and 'high' in page.splitlines()[0]
            term.send(b'/clear\r'); term.wait(b'Display cleared')
            frame(term, 30, 100, lambda s: 'In 1200   Out 50' in s and 'STORED_LOGIN_USED' not in s)
            term.send(b'check again\r'); term.wait(b'COMPLETED   Run 2')
            frame(term, 30, 100, lambda s: 'Ctx 2580 used   ~269420 left   In 3700   Out 130' in s.splitlines()[-2])
            mark = len(term.data); term.resize(10, 40); term.wait(b'\x1b[2J', mark)
            page = frame(term, 10, 40, lambda s: 'Ctx 2580 ~269k left In 3700 Out 130' in s.splitlines()[-2])
            assert 'high' in page.splitlines()[0] and 'gpt-6.3-astra' in page.splitlines()[0]
            mark = len(term.data); term.resize(30, 100); term.wait(b'\x1b[2J', mark)
            term.send(b'/status\r'); frame(term, 30, 100, lambda s: 'In / Out = session totals' in s)
            for command in (b'/model', b'/thinking', b'/thinking low', b'/model codex other'):
                start = len(term.data)
                term.send(command + b'\r'); term.wait(b'Use /new', start)
            start = len(term.data)
            term.send(b'/login\r'); term.wait(b'Use /new', start)
            assert b'Device code' not in term.data[start:]
            term.send(b'/new\r'); term.wait(b'Ctx 0 used   ~272000 left   In 0   Out 0', start)
            term.send(b'/login\r'); term.wait(b'Device code', start)
            term.send(b'\x03'); term.wait(b'Sign-in cancelled', start)
            start = len(term.data)
            term.send(b'/permissions none\r/thinking high\rcheck fixture\r')
            term.wait(b'Read/send not allowed', start)
            assert b'RUNNING' not in term.data[start:] and b'STORED_LOGIN_USED' not in term.data[start:]
            term.send(b'\x15')
        term.send(b'/quit\r'); term.finish()
    finally:
        term.close()
    if codex:
        exhausted_session(root, binary)
    for sig in (signal.SIGTERM, signal.SIGINT):
        term = Terminal(root, arguments=[], binary=binary)
        try:
            prompt(term, True)
            os.kill(term.pid, sig); term.finish(130)
        finally:
            term.close()
    cache.chmod(0o644)
    term = Terminal(root, arguments=[], binary=binary)
    try:
        term.send(b'/login\r'); term.wait(b'Device code')
        term.send(b'\r'); returned(term, b'permissions are unsafe')
        assert b'Enter device code:' not in term.data
        term.send(b'/quit\r'); term.finish()
    finally:
        term.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='mu-login-pty-') as directory:
        chooser(Path(directory))
        if len(sys.argv) > 2:
            fixture = os.path.abspath(sys.argv[2])
            handoff_failure(Path(directory), fixture)
            narrow_browser(Path(directory), fixture)
            exercise(Path(directory), fixture, sys.argv[3] == 'ON')
    print('tui_login: sign-in checks passed')
