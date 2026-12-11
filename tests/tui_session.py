#!/usr/bin/env python3
"""Offline sequential Runs through the real frontend, not another Agent loop."""
import re
import sys
import tempfile
from pathlib import Path
sys.dont_write_bytecode = True
from tui_pty import Terminal


def screen(raw):
    cells = [[' '] * 100 for _ in range(50)]
    row = column = 0
    text = raw.decode('utf-8')
    while text:
        if text.startswith('\x1b'):
            match = re.match(r'\x1b\[([0-9;?]*)([@-~])', text)
            assert match, repr(text[:64])
            args, kind = match.groups()
            text = text[match.end():]
            if kind == 'H':
                row, column = (int(n) - 1 for n in args.split(';'))
            elif kind == 'J' and args == '2':
                cells = [[' '] * 100 for _ in range(50)]
            elif kind == 'K':
                cells[row][column:] = [' '] * (100 - column)
        else:
            char, text = text[0], text[1:]
            if char == '\r':
                column = 0
            elif char == '\n':
                row = min(row + 1, 49)
            else:
                assert 0 <= row < 50 and 0 <= column < 100
                cells[row][column] = char
                column += 1
    return '\n'.join(''.join(line).rstrip() for line in cells)


def main():
    with tempfile.TemporaryDirectory(prefix='mu-session-pty-') as root:
        workspace = Path(root)
        (workspace / 'alpha').write_text('FIRST_FACT')
        (workspace / 'beta').write_text('SECOND_FACT')
        terminal = Terminal(workspace, extra=['--allow-write'], dimensions=(50, 100))
        try:
            terminal.send(b'read alpha\r')
            terminal.wait(b'COMPLETED (protocol; verify goal)')
            mark = len(terminal.data)
            terminal.send(b'read beta\r')
            terminal.wait(b'SECOND_FACT', mark)
            terminal.wait(b'COMPLETED (protocol; verify goal)', mark)
            visible = screen(terminal.data)
            assert visible.count('[user]\nread alpha\n') == 1
            assert visible.count('[user]\nread beta\n') == 1
            assert 'FIRST_FACT' in visible and 'SECOND_FACT' in visible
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
            mark = len(terminal.data)
            terminal.send(b'read alpha\r')
            terminal.wait(b'Session stopped', mark)
            assert b'RUNNING' not in terminal.data[mark:]
            terminal.send(b'\x15/new\r')
            terminal.wait(b'New empty session', mark)
            assert 'FIRST_FACT' not in screen(terminal.data)
            terminal.send(b'/lim\t17 29\r')
            terminal.wait(b'Limits changed for this process')
            assert 'requests=17 per session; steps=29 per Run' in screen(terminal.data)
            mark = len(terminal.data)
            terminal.send(b'write protected ALLOWED\r')
            current = terminal.approval(4, mark)
            assert current != challenge
            terminal.send(current + b'\r')
            terminal.wait(b'COMPLETED (protocol; verify goal)', mark)
            assert (workspace / 'protected').read_text() == 'ALLOWED'
            terminal.send(b'/quit\r')
            terminal.finish()
        finally:
            terminal.close()
    print('tui_session: follow-up, old USER display, completion, frozen failure, limits and fresh approval passed')


if __name__ == '__main__':
    main()
