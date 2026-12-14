#!/usr/bin/env python3
"""Explicit queued USERs through the existing production TUI/Host path, offline."""
import sys
import tempfile
import time
from pathlib import Path
sys.dont_write_bytecode = True
from tui_pty import Terminal
from tui_session import composer, screen
from tui_interaction import check_draft


def visible(terminal, predicate):
    deadline = time.monotonic() + 8
    while True:
        terminal.pump()
        text = screen(terminal.data)
        if predicate(text):
            return text
        assert terminal.status is None and time.monotonic() < deadline, text


def completed(terminal, run):
    return visible(terminal, lambda s: f'COMPLETED   Run {run}   Verify the result' in composer(s)[0])


def fifo(workspace):
    (workspace / 'alpha').write_text('FIRST_FACT')
    terminal = Terminal(workspace, extra=['--allow-write'], dimensions=(50, 100))
    try:
        terminal.send(b'read alpha\r')
        completed(terminal, 1)
        terminal.send(b'/queue add write first ONE\r/queue add write second TWO\r'
                      b'/queue add read first\r/queue add write third THREE\r'
                      b'/queue add write overflow BAD\r')
        terminal.wait(b'Follow-up queue full')
        check_draft(terminal, ['/queue add write overflow BAD'])
        assert not (workspace / 'first').exists() and not (workspace / 'overflow').exists()
        mark = len(terminal.data)
        terminal.send(b'\x15')
        challenge = terminal.approval(2, mark)
        assert not (workspace / 'first').exists()
        terminal.send(challenge + b'\rDRAFT')
        completed(terminal, 2)
        check_draft(terminal, ['DRAFT'])
        assert (workspace / 'first').read_text() == 'ONE' and not (workspace / 'second').exists()
        mark = len(terminal.data)
        terminal.send(b'\x15')
        second = terminal.approval(3, mark)
        assert challenge != second
        terminal.send(b'\r')
        terminal.wait(b'REFUSED', mark)
        visible(terminal, lambda s: 'Q2/4 paused' in s and 'Use /new before /queue take' in s)
        assert not (workspace / 'second').exists() and not (workspace / 'third').exists()
        terminal.send(b'/new\r')
        terminal.wait(b'New empty session')
        visible(terminal, lambda s: 'Q2/4 paused' in s and 'READY' in composer(s)[0])
        terminal.send(b'/queue take\r')
        check_draft(terminal, ['read first'])
        terminal.send(b'\r')
        completed(terminal, 4)
        assert 'Q1/4 paused' in screen(terminal.data)
        assert not (workspace / 'third').exists()
        terminal.send(b'/queue add read alpha\r')
        terminal.wait(b'Follow-up queue paused')
        check_draft(terminal, ['/queue add read alpha'])
        terminal.send(b'\x15/queue clear\r/quit\r')
        terminal.finish()
    finally:
        terminal.close()


def quiet(terminal):
    deadline = time.monotonic() + 0.2
    while time.monotonic() < deadline:
        terminal.pump()
        assert terminal.status is None


def sequence(workspace):
    terminal = Terminal(workspace, extra=['--allow-write'], dimensions=(50, 100))
    try:
        terminal.send(b'/queue add read alpha\r')
        terminal.wait(b'Queue requires an active/continuable session')
        check_draft(terminal, ['/queue add read alpha'])
        terminal.send(b'\x15begin\r')
        completed(terminal, 1)
        terminal.send(b'/queue a\twrite from_queue DATA')
        check_draft(terminal, ['/queue add write from_queue DATA'])
        terminal.send(b'\r/queue add read from_queue\r/queue add read alpha\r/queue\rHOLD')
        check_draft(terminal, ['HOLD'])
        current = visible(terminal, lambda s: 'Q3/4 held-draft' in s)
        assert 'Queued follow-ups   Not submitted' in current
        assert '↳ 1. write from_queue DATA' in current and '↳ 3. read alpha' in current
        assert current.split('Queued follow-ups')[0].count('› ') == 1 and not (workspace / 'from_queue').exists()
        terminal.send(b'\r')
        terminal.wait(b'Pending follow-ups have priority')
        check_draft(terminal, ['HOLD'])
        # Use raw to inspect request identities and actual returned data.
        terminal.send(b'\x15/tools raw\r/clear\r/queue add\r')
        terminal.wait(b'Usage: /queue add TEXT')
        check_draft(terminal, ['/queue add'])
        assert 'Q3/4 held-draft' in screen(terminal.data)
        mark = len(terminal.data)
        terminal.send(b'\x15')
        challenge = terminal.approval(2, mark)
        assert not (workspace / 'from_queue').exists()
        terminal.send(challenge + b'\r')
        current = completed(terminal, 4)
        assert current.split('COMPLETED')[0].count('› ') == 3 and '↳ ' not in current, current
        assert current.index('write from_queue DATA') < current.index('read from_queue') < current.index('read alpha')
        assert '[observation turn=3 request=2 OK]' in current and '[observation turn=4 request=2 OK]' in current
        assert 'DATA' in current.split('[observation turn=3 request=2 OK]')[1].split('• ')[0]
        assert 'FIRST_FACT' in current and (workspace / 'from_queue').read_text() == 'DATA'
        terminal.send(b'\x10\x10')
        check_draft(terminal, ['read from_queue'])
        terminal.send(b'\x15/quit\r')
        terminal.finish()
    finally:
        terminal.close()


def saved_draft(workspace):
    terminal = Terminal(workspace, dimensions=(50, 100))
    try:
        terminal.send(b'read alpha\r')
        completed(terminal, 1)
        terminal.send(b'/queue add read alpha\rMINE\x1b[D\x10')
        check_draft(terminal, ['read alpha'])
        # Erasing the recalled copy does not discard the original draft or
        # authorize replacing it with the next automatic submission.
        terminal.send(b'\x1b[H\x0b')
        check_draft(terminal, [''])
        quiet(terminal)
        status = composer(screen(terminal.data))[0]
        assert 'Q1/4 held-draft' in status and 'Run 1 ' in status, status
        terminal.send(b'\x0e!')
        check_draft(terminal, ['MIN!E'])
        terminal.send(b'\x1b')
        paused = visible(terminal, lambda s: 'Q1/4 paused' in s)
        assert composer(paused)[1] == ['MIN!E'], paused
        terminal.send(b'\r')
        current = completed(terminal, 2)
        assert '› MIN!E\n' in current and 'Q1/4 paused' in current
        terminal.send(b'/queue clear\r/quit\r')
        terminal.finish()
    finally:
        terminal.close()


def first_launch_failure(workspace, binary):
    terminal = Terminal(workspace, binary=binary, dimensions=(50, 100))
    try:
        # The fixture fails pthread_create on the second launch in this process.
        # Make that the FIRST launch of a fresh session, with no completed Run.
        terminal.send(b'read alpha\r')
        completed(terminal, 1)
        terminal.send(b'/new\rread alpha\r')
        terminal.wait(b'Cannot initialize worker')
        check_draft(terminal, ['read alpha'])
        terminal.send(b'\x15/queue add read alpha\r')
        quiet(terminal)
        current = screen(terminal.data)
        assert 'Queue requires an active/continuable session' in current, current
        check_draft(terminal, ['/queue add read alpha'])
        terminal.send(b'\x15/tools raw\rread alpha\r')
        current = completed(terminal, 2)
        assert '[observation turn=1 request=2 OK]' in current and 'Q1/4' not in current
        terminal.send(b'/quit\r')
        terminal.finish()
    finally:
        terminal.close()


def handoff_launch_failure(workspace, binary):
    terminal = Terminal(workspace, binary=binary, dimensions=(50, 100))
    try:
        terminal.send(b'read alpha\r')
        completed(terminal, 1)
        terminal.send(b'/handoff 1 2\r/new\r/permissions read\r/handoff\r/handoff send read alpha\r')
        terminal.wait(b'Cannot initialize worker')
        check_draft(terminal, ['/handoff send read alpha'])
        mark = len(terminal.data)
        terminal.send(b'\x15/handoff\r')
        terminal.wait(b'Selected observation', mark)
        terminal.send(b'/handoff send read alpha\r')
        assert 'FIRST_FACT' in completed(terminal, 2)
        terminal.send(b'/quit\r')
        terminal.finish()
    finally:
        terminal.close()


def partial_input(workspace):
    terminal = Terminal(workspace, extra=['--allow-write'], dimensions=(50, 100))
    try:
        terminal.send(b'read alpha\r'); completed(terminal, 1)
        terminal.send(b'/queue add write delayed BAD\r\xe4')
        terminal.wait(b'Follow-up queued')
        quiet(terminal)
        assert 'COMPLETED   Run 1 ' in composer(screen(terminal.data))[0]
        assert not (workspace / 'delayed').exists()
        terminal.send(b'\xbd\xa0'); check_draft(terminal, ['你'])
        terminal.send(b'\x15\x1b[')
        quiet(terminal)
        assert 'COMPLETED   Run 1 ' in composer(screen(terminal.data))[0]
        terminal.send(b'H\x1b')
        visible(terminal, lambda s: 'Q1/4 paused' in s)
        terminal.send(b'/queue clear\r/queue add write pasted BAD\r\x1b[200~')
        quiet(terminal)
        assert 'COMPLETED   Run 1 ' in composer(screen(terminal.data))[0]
        terminal.send(b'/queue clear\r\x1b[201~')
        check_draft(terminal, ['/queue clear', ''])
        assert 'Q1/4 held-draft' in screen(terminal.data)
        assert not (workspace / 'pasted').exists()
        terminal.send(b'\x15/queue pause\r/queue clear\r/quit\r')
        terminal.finish()
    finally:
        terminal.close()


def pause_and_resize(workspace):
    terminal = Terminal(workspace, dimensions=(50, 100))
    try:
        terminal.send(b'begin\r')
        completed(terminal, 1)
        terminal.send(b'/queue add read alpha\r/queue pause\r')
        visible(terminal, lambda s: 'Q1/4 paused' in s)
        terminal.send(b'ordinary\r')
        current = completed(terminal, 2)
        assert 'Q1/4 paused' in current and 'FIRST_FACT' not in current
        terminal.send(b'/queue clear\r/queue add read alpha\r\x1b[200~')
        visible(terminal, lambda s: 'Q1/4 armed' in s)
        terminal.resize(6, 30)
        terminal.wait(b'Window too small')
        terminal.send(b'\x1b[201~')
        quiet(terminal)
        terminal.send(b'\x03')
        quiet(terminal)
        terminal.resize(50, 100)
        current = visible(terminal, lambda s: 'Q1/4 paused' in s and 'Run 2 ' in composer(s)[0])
        assert 'FIRST_FACT' not in current
        terminal.send(b'/queue clear\r/queue add read alpha\r/new\r')
        current = visible(terminal, lambda s: 'Q1/4 paused' in s and 'READY' in composer(s)[0])
        assert '↳ ' not in current and '› ' not in current.split('READY')[0]
        terminal.send(b'/queue\r')
        visible(terminal, lambda s: '↳ 1. read alpha' in s)
        terminal.send(b'/queue take\r')
        check_draft(terminal, ['read alpha'])
        terminal.send(b'\x15/quit\r')
        terminal.finish()
    finally:
        terminal.close()


def cancellation(workspace):
    terminal = Terminal(workspace, extra=['--allow-write', '--allow-exec'], dimensions=(50, 100))
    try:
        terminal.send(b'wait\r'); terminal.send(terminal.approval() + b'\r')
        terminal.sleep_child()
        terminal.send(b'plain text\r')
        terminal.wait(b'Run in progress; use /queue add TEXT explicitly')
        check_draft(terminal, ['plain text'])
        terminal.send(b'\x15/queue add write after_cancel BAD\r')
        terminal.wait(b'Follow-up queued')
        terminal.send(b'\x1b')
        terminal.wait(b'side effects may remain')
        visible(terminal, lambda s: 'Q1/4 paused' in s)
        assert not (workspace / 'after_cancel').exists()
        terminal.send(b'/queue take\r')
        current = visible(terminal, lambda s: 'Use /new before /queue take' in s)
        assert 'Q1/4 paused' in current and '↳ 1. write after_cancel BAD' in current
        assert composer(current)[1] == ['/queue take']
        terminal.send(b'\x15/new\r/queue take\r')
        check_draft(terminal, ['write after_cancel BAD'])
        assert not (workspace / 'after_cancel').exists()
        terminal.send(b'\x15/quit\r'); terminal.finish()
    finally:
        terminal.close()


def stopped(workspace, budget):
    terminal = Terminal(workspace, extra=['--steps', '1'] if budget else [], dimensions=(50, 100))
    try:
        terminal.send(b'hello\r'); completed(terminal, 1)
        terminal.send(b'/queue add read alpha\r/queue add write after_stop BAD\rHOLD')
        check_draft(terminal, ['HOLD'])
        if not budget:
            (workspace / 'AGENTS.md').write_bytes(b'bad\x00rules')
        mark = len(terminal.data)
        terminal.send(b'\x15')
        terminal.wait(b'BUDGET EXHAUSTED' if budget else b'FRONTEND FAILURE', mark)
        visible(terminal, lambda s: 'Q1/4 paused' in s)
        terminal.send(b'\x10'); check_draft(terminal, ['read alpha'])
        assert not (workspace / 'after_stop').exists()
        terminal.send(b'\x15/quit\r'); terminal.finish()
    finally:
        terminal.close()
        if not budget:
            (workspace / 'AGENTS.md').unlink()


def launch_failure(workspace, binary):
    terminal = Terminal(workspace, extra=['--allow-write'], binary=binary, dimensions=(50, 100))
    try:
        terminal.send(b'read alpha\r'); completed(terminal, 1)
        terminal.send(b'/queue add write recovered GOOD\r')
        terminal.wait(b'Cannot initialize worker')
        quiet(terminal)
        current = screen(terminal.data)
        assert 'Q1/4 paused' in current and 'Run 1 ' in composer(current)[0]
        assert not (workspace / 'recovered').exists()
        terminal.send(b'/queue take\r'); check_draft(terminal, ['write recovered GOOD'])
        mark = len(terminal.data)
        terminal.send(b'\r')
        challenge = terminal.approval(2, mark)
        terminal.send(challenge + b'\r'); completed(terminal, 2)
        assert (workspace / 'recovered').read_text() == 'GOOD'
        # This adapter can complete after a denial. The committed DENIED fact
        # must still pause the remaining queue; it is not a refused session.
        mark = len(terminal.data)
        terminal.send(b'/tools raw\r/queue add write refused NEVER\r/queue add read alpha\r')
        terminal.approval(3, mark)
        terminal.send(b'/queue clear\r')
        completed(terminal, 3)
        quiet(terminal)
        current = screen(terminal.data)
        assert '[observation turn=3 request=2 DENIED]' in current and 'Q1/4 paused' in current, current
        assert not (workspace / 'refused').exists()
        terminal.send(b'/queue take\r')
        check_draft(terminal, ['read alpha'])
        terminal.send(b'\r')
        completed(terminal, 4)
        terminal.send(b'/queue add read alpha\r')
        completed(terminal, 5)
        terminal.send(b'/quit\r'); terminal.finish()
    finally:
        terminal.close()


def main():
    with tempfile.TemporaryDirectory(prefix='mu-followup-pty-') as root:
        workspace = Path(root)
        fifo(workspace)
        sequence(workspace)
        saved_draft(workspace)
        partial_input(workspace)
        pause_and_resize(workspace)
        cancellation(workspace)
        stopped(workspace, True)
        stopped(workspace, False)
        if len(sys.argv) > 2:
            fault = str(Path(sys.argv[2]).resolve(strict=True))
            launch_failure(workspace, fault)
            first_launch_failure(workspace, fault)
            handoff_launch_failure(workspace, fault)
    print('tui_followup: FIFO, draft/partial input, approval, cancellation, failure, take and no implicit retry passed')


if __name__ == '__main__':
    main()
