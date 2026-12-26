#!/usr/bin/env python3
"""Check the actual VT workbench, not just strings found in the byte stream."""
import re
import sys
import tempfile
import time
from pathlib import Path
sys.dont_write_bytecode = True
from tui_pty import Terminal
from tui_session import composer, screen


def frame(term, rows, cols, predicate):
    deadline = time.monotonic() + 5
    while True:
        term.pump()
        text = screen(term.data, rows, cols)
        if predicate(text):
            return text
        assert term.status is None and time.monotonic() < deadline, text


def narrow(workspace):
    term = Terminal(workspace, dimensions=(10, 40))
    try:
        term.send(b'read main.c\r')
        frame(term, 10, 40, lambda s: 'COMPLETED' in composer(s)[0])
        term.send(b'/queue add read main.c\rDRAFT')
        text = frame(term, 10, 40, lambda s: composer(s)[1] == ['DRAFT'])
        assert 'Q1/4 held-draft' in composer(text)[0] and 'COMPLETED   Run 1' in composer(text)[0], text
        assert '…' not in composer(text)[0], text
        term.send(b'\x1b')
        frame(term, 10, 40, lambda s: 'Q1/4 paused' in composer(s)[0])
        term.send(b'\x15/queue clear\r/clear\r' + b'a' * 36 + b'\nB\r')
        frame(term, 10, 40, lambda s: 'Run 2' in composer(s)[0])
        term.send(b'\x1b[5~')
        text = frame(term, 10, 40, lambda s: '› ' + 'a' * 36 in s)
        assert '› ' + 'a' * 36 + '\n   B' in text, text
        term.send(b'\x04'); term.finish()
    finally:
        term.close()


def accents(workspace):
    term = Terminal(workspace, dimensions=(14, 40))
    try:
        prefix = 'a' * 33
        text = prefix + 'a\u0308\u0301か\u3099'
        term.send(b'\x1b[200~' + (text + 'B').encode() + b'\x1b[201~')
        frame(term, 14, 40, lambda s: composer(s)[1] == [text, 'B'])
        term.send(b'\x1b[D\x1b[D\n')
        frame(term, 14, 40, lambda s: composer(s)[1] == [text[:-2], 'か\u3099B'])
        term.send(b'\x1b[3~\x7f\x7f')
        frame(term, 14, 40, lambda s: composer(s)[1] == [prefix + 'B'])
        term.send(b'\x15e')
        frame(term, 14, 40, lambda s: composer(s)[1] == ['e'])
        term.send('\u0301'.encode())
        frame(term, 14, 40, lambda s: composer(s)[1] == ['e\u0301'])
        term.send(b'\x15e')
        frame(term, 14, 40, lambda s: composer(s)[1] == ['e'])
        # Exactly 16384 original UTF-8 bytes, mostly occupying one cell.
        long_edit = ('ae' + '\u0301' * 8191).encode()
        mark = len(term.data)
        term.send(b'\x15\x1b[200~' + long_edit + b'\x1b[201~')
        term.wait(long_edit, mark)
        term.send(b'\x7f')
        frame(term, 14, 40, lambda s: composer(s)[1] == ['a'])
        term.send(b'\x04'); term.finish()
    finally:
        term.close()


def wide(workspace):
    term = Terminal(workspace, extra=['--allow-write'], dimensions=(42, 156))
    try:
        term.send(b'one\ntwo\nthree\nfour\nfive')
        text = frame(term, 42, 156, lambda s: 'five' in s)
        assert composer(text)[1] == ['two', 'three', 'four', 'five'] and '↑─' in text, text
        term.send(b'\x1b[1;5H')
        text = frame(term, 42, 156, lambda s: '↓─' in s)
        assert composer(text)[1] == ['one', 'two', 'three', 'four'], text
        term.send(b'\x15/tools raw\rwrite unique one\r')
        challenge = term.approval().decode()
        text = frame(term, 42, 156, lambda s: challenge in s and 'Enter denies' in s)
        assert text.count('"path":"unique"') == 1 and text.count(challenge) == 1, text
        assert '[proposed turn=1 model=1 action=1]' in text, text
        term.send(b'\r'); term.wait(b'REFUSED')
        assert not (workspace / 'unique').exists()
        term.send(b'\x04'); term.finish()
    finally:
        term.close()


def preview(workspace):
    term = Terminal(workspace, extra=['--allow-write'], dimensions=(42, 40), no_color=True)
    try:
        term.send('/tools full\rwrite preview 中文\n第二行\r'.encode())
        challenge = term.approval()
        text = frame(term, 42, 40, lambda s: 'APPROVAL' in s and 'Enter denies' in s)
        assert 'Preview diff' not in text and not (workspace / 'preview').exists(), text
        term.send(challenge + b'\r')
        text = frame(term, 42, 40, lambda s: 'COMPLETED' in s and 'Preview diff' in s)
        assert '+ 中文\n   + 第二行' in text and 'No final LF' in text, text
        assert (workspace / 'preview').read_text() == '中文\n第二行'
        term.send(b'/tools raw\r')
        raw = '"after_preview":"中文\\n第二行"'
        text = frame(term, 42, 40, lambda s: s.replace('\n   ', '').count(raw) == 2)
        assert 'Preview diff' not in text, text
        term.send(b'\x04'); term.finish()
    finally:
        term.close()


def main():
    # Keep the directory on one row for the 80-column startup assertion.
    with tempfile.TemporaryDirectory(prefix='mu-layout-', dir=Path('/tmp').resolve()) as root:
        workspace = Path(root) / 'sample'
        workspace.mkdir()
        term = Terminal(workspace, arguments=[], dimensions=(24, 80))
        try:
            # A PTY read can split the first screen anywhere, even inside a glyph.
            text = frame(term, 24, 80, lambda s: '/model PROVIDER MODEL' in s and 'Ctrl-D exit' in s)
            assert '--- input' not in text and 'bounded conversation' not in text, text
            assert 'sample' in text.splitlines()[0] and '/help' in text.splitlines()[0]
            assert 'Read/send: this process' in text and '/permissions read' not in text
            assert 'root AGENTS.md' in text and '/queue add' not in text and 'Ctrl-Home' not in text
            assert len([line for line in text.splitlines()[1:-5] if line.strip()]) <= 11, text
            assert text.count('─' * 40) == 2 and '› ' in text
            assert b'\x1b[1;36m' in term.data and b'\x1b[0m' in term.data
            term.send(b'/help\r')
            frame(term, 24, 80, lambda s: '/queue add' in s and '/tools' in s)
            term.send(b'\x04'); term.finish()
            assert b'\x1b[0m\x1b[?2004l' in term.data
        finally:
            term.close()
        (workspace / 'main.c').write_text('int main(void) {\n    return 0;\n}\n\x1b[35mINJECT\x1b[0m')
        term = Terminal(workspace, extra=['--allow-write'], dimensions=(24, 80), no_color=True)
        try:
            term.send('甲乙\nline two\nline three'.encode())
            text = frame(term, 24, 80, lambda s: 'line three' in s)
            assert '› 甲乙\n   line two\n   line three' in text and text.splitlines()[-7].strip().startswith('READY'), text
            term.send(b'\x15read main.c\r')
            text = frame(term, 24, 80, lambda s: 'COMPLETED' in s)
            assert '› read main.c' in text and '→ Read' in text and 'OK' in text and '• ' in text, text
            assert '[proposed' not in text and '"offset":' not in text and '"content":' not in text, text
            assert r'\x1b[35mINJECT\x1b[0m' in text, text
            assert b'\x1b[35m' not in term.data and not re.search(rb'\x1b\[[0-9;]*m', term.data)
            assert text.splitlines()[-5].strip().startswith('COMPLETED')
            term.send(b'write guarded VALUE\r')
            challenge = term.approval(2).decode()
            text = frame(term, 24, 80, lambda s: challenge in s)
            assert text.count('"path":"guarded"') == 1 and text.count(challenge) == 1, text
            assert 'Enter denies' in text and 'Enter send' not in text and 'APPROVAL' in text
            mark = len(term.data)
            term.resize(10, 40)
            term.wait(b'\x1b[2J', mark)
            text = frame(term, 10, 40, lambda s: 'APPROVAL' in s and challenge in s and 'Enter denies' in s)
            assert 'Enter denies' in text and not (workspace / 'guarded').exists(), text
            term.send(b'\r'); term.wait(b'REFUSED')
            assert not (workspace / 'guarded').exists()
            term.send(b'\x04'); term.finish()
        finally:
            term.close()
        narrow(workspace)
        accents(workspace)
        wide(workspace)
        preview(workspace)
    print('tui_layout: quiet startup, contextual help, composer, semantic tools, narrow approval and NO_COLOR passed')


if __name__ == '__main__':
    main()
