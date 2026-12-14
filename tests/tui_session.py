#!/usr/bin/env python3
"""Offline sequential Runs through the real frontend, not another Agent loop."""
import codecs
import re
import unicodedata
import sys
import tempfile
from pathlib import Path
sys.dont_write_bytecode = True
from tui_pty import Terminal


def screen(raw, rows=50, columns=100):
    # A resize repaints from ED. A read can end inside a UTF-8 scalar or CSI.
    cells = [[' '] * columns for _ in range(rows)]
    row = column = 0
    text = codecs.getincrementaldecoder('utf-8')().decode(raw.rsplit(b'\x1b[2J', 1)[-1])
    csi = re.compile(r'\x1b\[([0-9;?]*)([@-~])')
    pos = 0
    while pos < len(text):
        if text[pos] == '\x1b':
            match = csi.match(text, pos)
            if not match:
                assert re.fullmatch(r'\x1b(?:\[[0-9;?]*)?', text[pos:]), repr(text[pos:pos + 64])
                break
            args, kind = match.groups()
            pos = match.end()
            if kind == 'H':
                row, column = (int(n) - 1 for n in args.split(';'))
            elif kind == 'K':
                cells[row][column:] = [' '] * (columns - column)
        else:
            char = text[pos]
            pos += 1
            if char == '\r':
                column = 0
            elif char == '\n':
                row = min(row + 1, rows - 1)
            elif unicodedata.category(char) in ('Mn', 'Me'):
                base = column - 1
                if base >= 0 and not cells[row][base]:
                    base -= 1
                assert base >= 0 and cells[row][base].strip(), (row, column, repr(char))
                cells[row][base] += char
            else:
                width = 2 if unicodedata.east_asian_width(char) in ('W', 'F') else 1
                assert 0 <= row < rows and 0 <= column <= columns - width
                cells[row][column] = char
                if width == 2:
                    cells[row][column + 1] = ''
                column += width
    return '\n'.join(''.join(line).rstrip() for line in cells)


def composer(text):
    lines = text.splitlines()
    top = next((i for i in range(len(lines) - 3, 0, -1) if '─' * 10 in lines[i]), None)
    if top is None:
        return '', []
    return lines[top - 1].strip(), [line[3:] for line in lines[top + 1:-2]]


def main():
    with tempfile.TemporaryDirectory(prefix='mu-session-pty-') as root:
        workspace = Path(root)
        (workspace / 'alpha').write_text('FIRST_FACT')
        (workspace / 'beta').write_text('SECOND_FACT')
        terminal = Terminal(workspace, extra=['--allow-write', '--requests', '1'], dimensions=(50, 100))
        try:
            original = workspace.rename(root + '-moved')
            workspace.mkdir()
            try:
                terminal.send(b'read alpha\r')
                terminal.wait(b'Workspace changed', timeout=2)
                assert b'RUNNING' not in terminal.data and 'read alpha' in screen(terminal.data)
            finally:
                workspace.rmdir()
                original.rename(workspace)
            terminal.send(b'\x15')
            terminal.send(b'read alpha\r')
            terminal.wait(b'COMPLETED   Run 1   Verify the result')
            mark = len(terminal.data)
            terminal.send(b'read beta\r')
            terminal.wait(b'SECOND_FACT', mark)
            terminal.wait(b'COMPLETED   Run 2   Verify the result', mark)
            visible = screen(terminal.data)
            assert visible.count('› read alpha\n') == 1 and visible.count('› read beta\n') == 1
            assert 'FIRST_FACT' in visible and 'SECOND_FACT' in visible
            mark = len(terminal.data)
            terminal.send(b'/handoff 1 2\r')
            terminal.wait(b'Selected observation')
            terminal.wait(b'FIRST_FACT', mark)
            preview = screen(terminal.data)
            assert 'FIRST_FACT' in preview and 'SECOND_FACT' not in preview
            terminal.send(b'/handoff clear\r')
            terminal.wait(b'Selection cleared')
            terminal.send(b'/tools full\r')
            terminal.wait(b'Tools: full')
            visible = screen(terminal.data)
            assert '[observation turn=1 request=2 OK]' in visible
            assert '[observation turn=2 request=2 OK]' in visible
            mark = len(terminal.data)
            terminal.send(b'/sta\t')
            terminal.wait(b'Command completed', mark)
            assert '/status' in screen(terminal.data)
            assert 'Effective configuration' not in terminal.data[mark:].decode()
            terminal.send(b'\r')
            terminal.wait(b'Effective configuration', mark)
            terminal.send(b'/limits 17 29\r')
            terminal.wait(b'Use /new after cleanup')
            terminal.send(b'/clear\r')
            terminal.wait(b'Display cleared')
            mark = len(terminal.data)
            terminal.send(b'write protected UNCHANGED\r')
            challenge = terminal.approval(3, mark)
            # Completion and paste cannot transform text into an approval.
            terminal.send(b'yes 2:2 stale\r')
            terminal.wait(b'REFUSED', mark)
            assert not (workspace / 'protected').exists()
            terminal.send(b'/handoff 3 2\r')
            terminal.wait(b'Handoff requires a completed session', mark)
            mark = len(terminal.data)
            terminal.send(b'read alpha\r')
            terminal.wait(b'Session stopped', mark)
            assert b'RUNNING' not in terminal.data[mark:]
            terminal.send(b'\x15/new\r')
            terminal.wait(b'New empty session', mark)
            assert 'FIRST_FACT' not in screen(terminal.data)
            terminal.send(b'/lim\t17 29\r')
            terminal.wait(b'Limits changed for this process')
            assert '17 requests per session   29 steps per Run' in screen(terminal.data)
            assert 'request cap inactive' in screen(terminal.data) and b'HTTP attempts:' not in terminal.data
            mark = len(terminal.data)
            terminal.send(b'write protected ALLOWED\r')
            current = terminal.approval(4, mark)
            assert current != challenge
            terminal.send(current + b'\r')
            terminal.wait(b'COMPLETED   Run 4   Verify the result', mark)
            assert (workspace / 'protected').read_text() == 'ALLOWED'
            terminal.send(b'/quit\r')
            terminal.finish()
        finally:
            terminal.close()
    print('tui_session: follow-up, old USER display, completion, frozen failure, limits and fresh approval passed')


if __name__ == '__main__':
    main()
