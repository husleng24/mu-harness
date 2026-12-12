#!/usr/bin/env python3
"""Exercise slash selection in the real terminal without running a provider."""
import sys
import tempfile
from pathlib import Path
sys.dont_write_bytecode = True
from tui_layout import frame
from tui_pty import Terminal
from tui_session import composer


def commands(workspace):
    term = Terminal(workspace, dimensions=(24, 80))

    def visible(test):
        return frame(term, 24, 80, test)

    try:
        term.send(b'/')
        page = visible(lambda s: '▸ /help' in s and 'Tab' in s.splitlines()[-1])
        assert 'Commands' in page and '/model' in page and '/permissions' in page
        assert composer(page)[1] == ['/'] and 'Esc' in page.splitlines()[-1]
        term.send(b'\x1b[B')
        visible(lambda s: '▸ /model' in s and composer(s)[1] == ['/'])
        term.send(b'\x1b[A\x1b[A')
        visible(lambda s: '▸ /quit' in s)
        term.send(b'\r')
        visible(lambda s: composer(s)[1] == ['/quit'] and '▸ ' not in s)
        assert term.status is None
        term.send(b'\x15/st')
        page = visible(lambda s: '▸ /status' in s)
        assert '▸ /help' not in page and 'Effective configuration' not in page
        term.send(b'\r')
        page = visible(lambda s: composer(s)[1] == ['/status'] and '▸ ' not in s)
        assert 'Effective configuration' not in page
        term.send(b'\r')
        visible(lambda s: 'Effective configuration' in s)
        term.send(b'/tools ')
        page = visible(lambda s: '▸ /tools compact' in s)
        assert '/tools raw' in page and '/tools full' in page
        term.send(b'\x1b[B\t')
        visible(lambda s: composer(s)[1] == ['/tools full'] and 'Tools: compact' in s)
        term.send(b'\r')
        visible(lambda s: 'Tools: full' in s)
        term.send(b'/permissions write off\r')
        visible(lambda s: 'write: off' in s and 'Permissions updated' in s)
        term.send(b'/per')
        visible(lambda s: '▸ /permissions' in s)
        term.send(b'\x1b')
        visible(lambda s: '▸ ' not in s and composer(s)[1] == ['/per'])
        term.send(b'missions w')
        visible(lambda s: '▸ /permissions write on' in s and '/permissions write off' in s)
        term.send(b'\t')
        visible(lambda s: composer(s)[1] == ['/permissions write on'] and '▸ ' not in s)
        term.send(b'\x15/permissions\r')
        visible(lambda s: 'Review workspace' in s and 'write: off' in s)
        term.send(b'/queue a\t')
        page = visible(lambda s: composer(s)[1] == ['/queue add'])
        assert '▸ ' not in page, page
        term.send(b'\r')
        term.wait(b'Queue requires an active/continuable session')
        term.send(b'\x15/no-such')
        visible(lambda s: composer(s)[1] == ['/no-such'] and '▸ ' not in s)
        term.send(b'\r')
        term.wait(b'Unknown slash command')
        term.send(b'not /st')
        visible(lambda s: composer(s)[1] == ['not /st'] and '▸ ' not in s)
        term.send(b'\x15/st\x1b[D')
        visible(lambda s: composer(s)[1] == ['/st'] and '▸ ' not in s)
        term.send(b'\x1b[C')
        visible(lambda s: '▸ /status' in s)
        term.send(b'\n/sta')
        visible(lambda s: composer(s)[1] == ['/st', '/sta'] and '▸ ' not in s)
        term.send(b'\x15\x1b[200~/quit\r\x1b[201~')
        visible(lambda s: composer(s)[1] == ['/quit', ''] and '▸ ' not in s)
        assert b'RUNNING' not in term.data
        term.send(b'\x15/quit\r'); term.finish()
    finally:
        term.close()


def narrow(workspace):
    term = Terminal(workspace, extra=['--allow-write'], dimensions=(10, 40), no_color=True)
    try:
        term.send(b'/')
        page = frame(term, 10, 40, lambda s: '▸ /help' in s and 'Esc' in s.splitlines()[-1])
        assert 'READY' in composer(page)[0] and composer(page)[1] == ['/']
        term.send(b'\x1b[A')
        frame(term, 10, 40, lambda s: '▸ /quit' in s)
        mark = len(term.data)
        term.resize(24, 80); term.wait(b'\x1b[2J', mark)
        frame(term, 24, 80, lambda s: '▸ /quit' in s and composer(s)[1] == ['/'])
        term.send(b'\x15write guarded BLOCKED\r'); term.approval()
        term.send(b'/')
        page = frame(term, 24, 80, lambda s: composer(s)[1] == ['/'])
        assert 'APPROVAL' in composer(page)[0] and '▸ ' not in page and 'Enter denies' in page
        term.send(b'\r'); term.wait(b'REFUSED')
        assert not (workspace / 'guarded').exists()
        term.send(b'\x04'); term.finish()
    finally:
        term.close()


def running(workspace):
    term = Terminal(workspace, extra=['--allow-exec'], dimensions=(24, 80))
    try:
        term.send(b'wait\r'); term.send(term.approval() + b'\r')
        term.sleep_child()
        term.send(b'/')
        page = frame(term, 24, 80, lambda s: '▸ /help' in s)
        assert 'RUNNING' in composer(page)[0] and 'Ctrl-C cancel' in page
        term.send(b'\x1b')
        frame(term, 24, 80, lambda s: '▸ ' not in s and 'RUNNING' in composer(s)[0] and composer(s)[1] == ['/'])
        term.send(b'st')
        frame(term, 24, 80, lambda s: '▸ /status' in s)
        term.send(b'\x03'); term.wait(b'side effects may remain')
        term.send(b'\x04'); term.finish()
    finally:
        term.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='mu-slash-pty-') as root:
        commands(Path(root))
        narrow(Path(root))
        running(Path(root))
    print('tui_menu: live filtering, navigation, no implicit execution, resize and approval isolation passed')
