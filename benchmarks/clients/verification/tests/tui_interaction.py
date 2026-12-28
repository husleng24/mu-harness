#!/usr/bin/env python3
"""Editing and tool presentation through the production frontend, offline."""
import sys
import tempfile
import time
from pathlib import Path
sys.dont_write_bytecode = True
from tui_pty import Terminal
from tui_session import composer, screen


def check_draft(terminal, expected):
    deadline = time.monotonic() + 3
    while True:
        terminal.pump()
        _, lines = composer(screen(terminal.data))
        actual = lines[:len(expected)]
        if expected == [''] and lines in (['Ask a follow-up'], ['Describe a task or type /help'], ['Type the exact approval above']):
            return
        if actual == expected:
            return
        assert time.monotonic() < deadline and terminal.status is None, (expected, actual)


def observation(terminal):
    visible = screen(terminal.data)
    return visible.split('✓ ', 1)[1].split('• ', 1)[0]


def main():
    with tempfile.TemporaryDirectory(prefix='mu-interaction-pty-') as root:
        workspace = Path(root)
        (workspace / 'alpha').write_text('FIRST_FACT')
        (workspace / 'beta').write_text('SECOND_FACT')
        (workspace / 'gamma').write_text('line1\nline2\nline3\nline4\nline5\nline6\nTAIL_LITERAL\n\x1b[31mUNTRUSTED')
        terminal = Terminal(workspace, extra=['--allow-write'], dimensions=(50, 100))
        try:
            terminal.send(b'one\nsecond\x1b[AY')
            check_draft(terminal, ['oneY', 'second'])
            terminal.send(b'\x1b[HX\x1b[1;5F\x1b[1;5DX')
            check_draft(terminal, ['XoneY', 'Xsecond'])
            terminal.send(b'\x15read alpha\r')
            terminal.wait(b'COMPLETED   Run 1   Verify the result')
            mark = len(terminal.data)
            terminal.send(b'read beta\r')
            terminal.wait(b'SECOND_FACT', mark)
            terminal.wait(b'COMPLETED   Run 2   Verify the result', mark)
            terminal.send(b'/activity\r')
            terminal.wait(b'Session operations', mark)
            observed = b'activity turn=2 observed request=2 model=1 action=1'
            terminal.wait(observed, mark)
            # The PTY can split before lower rows replace the old tool output.
            # Each frame ends by restoring the empty composer cursor (50 rows).
            terminal.wait(b'\x1b[48;4H', terminal.data.index(observed, mark))
            assert 'activity turn=1 observed request=2 model=1 action=1' in screen(terminal.data)
            assert 'SECOND_FACT' not in screen(terminal.data)
            mark = len(terminal.data)
            terminal.send(b'/activity\r')
            terminal.wait(b'SECOND_FACT', mark)
            terminal.send(b'UNSENT\x1b[D\x10')
            check_draft(terminal, ['read beta'])
            terminal.send(b'\x10')
            check_draft(terminal, ['read alpha'])
            terminal.send(b'\x0e\x0e!')
            check_draft(terminal, ['UNSEN!T'])
            assert screen(terminal.data).count('✓ OK') == 2 and 'Run 3' not in screen(terminal.data)
            terminal.send(b'\x15/clear\r\x10')
            check_draft(terminal, ['read beta'])
            terminal.send(b'\x15/new\r\x10')
            terminal.wait(b'New empty session')
            check_draft(terminal, [''])
            mark = len(terminal.data)
            terminal.send(b'read gamma\r')
            terminal.wait(b'COMPLETED   Run 3   Verify the result', mark)
            assert 'display folded' in observation(terminal)
            assert 'TAIL_LITERAL' not in observation(terminal)
            assert 'end of file' in observation(terminal)
            terminal.send(b'/tools fu\t')
            check_draft(terminal, ['/tools full'])
            assert 'Tools: compact' in screen(terminal.data)
            mark = len(terminal.data)
            terminal.send(b'\r')
            terminal.wait(b'Tools: full', mark)
            assert '  | TAIL_LITERAL\n' in observation(terminal) and '"more":false' in observation(terminal)
            assert '\\x1b[31mUNTRUSTED' in observation(terminal)
            assert 'display folded' not in observation(terminal)
            mark = len(terminal.data)
            terminal.send(b'/tools raw\r')
            terminal.wait(b'Tools: raw', mark)
            assert '\\nline2\\n' in observation(terminal) and 'TAIL_LITERAL' in observation(terminal)
            terminal.send(b'/tools wrong\r')
            terminal.wait(b'Unknown slash command')
            assert 'Tools: raw' in screen(terminal.data)
            terminal.send(b'/tools compact\r/clear\r')
            terminal.wait(b'Display cleared')
            task = b'write guarded ' + b'x' * 600 + b'APPROVAL_TAIL'
            mark = len(terminal.data)
            terminal.send(task + b'\r')
            challenge = terminal.approval(4, mark)
            visible = screen(terminal.data)
            authorization = visible.split('! Review request', 1)[1].split('Approve exactly', 1)[0]
            assert 'APPROVAL_TAIL' in authorization.replace('\n   ', '')
            assert 'display folded' in visible
            terminal.send(b'\x10\x0e')
            terminal.wait(b'Input recall disabled during approval')
            check_draft(terminal, [''])
            terminal.send(b'\x1b[200~\x10\x0e' + challenge + b'\r\x1b[201~')
            terminal.wait(b'Paste rejected')
            assert not (workspace / 'guarded').exists()
            mark = len(terminal.data)
            terminal.send(b'\r')
            terminal.wait(b'REFUSED', mark)
            terminal.send(b'UNACCEPTED\r')
            terminal.wait(b'Session stopped')
            terminal.send(b'\x15\x10\x1b[1;5H')
            check_draft(terminal, [task[:96].decode(), task[96:192].decode()])
            assert not (workspace / 'guarded').exists()
            terminal.send(b'\x15/quit\r')
            terminal.finish()
        finally:
            terminal.close()
    print('tui_interaction: editing, draft recall, tool views, full approval and no implicit execution passed')


if __name__ == '__main__':
    main()
