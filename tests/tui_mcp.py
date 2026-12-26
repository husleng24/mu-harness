#!/usr/bin/env python3
"""Launch approval and each outgoing call have independent lifetimes."""
from pathlib import Path
import json
import re
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
from tui_history import history
from tui_jobs import current, screen, tool
from tui_pty import Terminal, reaped


def start(t, accept):
    mark = len(t.data)
    t.send(b'\x15/mcp start\r')
    page = screen(t, 'MCP START REVIEW', 'mcp_server.py', 'start mcp ')
    challenge = re.search(r'start mcp [a-f0-9]{16}', page)[0].encode()
    t.send((challenge if accept else b'no') + b'\r')
    t.wait(b'Excluded unsafe' if accept else b'MCP launch declined', mark)
    return challenge


def service(mode="ok"):
    return json.dumps({'name': 'local', 'argv': [sys.executable, 'mcp_server.py', mode], 'cwd': '.'})


def exercise(work, home, saved):
    t = Terminal(work, arguments=['--demo', '--mcp', service()], home=home, dimensions=(45, 112))
    log = work / 'trace'
    try:
        if saved:
            t.command('/sessions enable', 'plaintext')
            t.command('/sessions on', 'Session saving enabled')
            t.command('/mcp start', 'Start a saved task')
        t.command('hello', 'COMPLETED   Run 1')
        t.command('/mcp', 'mcp_server.py')
        first = start(t, False)
        assert not log.exists()
        second = start(t, True)
        assert first != second
        screen(t, 'ready', 'Excluded hidden', 'mcp__local__echo')
        assert log.read_text() == 'start\n'
        t.command('/mcp start', 'Use /mcp stop')
        tool(t, 2, 'mcp__local__echo', {'message':'ok', 'count':2})
        screen(t, 'RESPONSE_okok')
        assert log.read_text() == 'start\ncall ok\n'
        assert b'SECRET_META' not in t.data
        t.command('/mcp stop', 'stopped')
        start(t, True)
        tool(t, 3, 'mcp__local__echo', {'message':'denied', 'count':2}, False)
        assert log.read_text() == 'start\ncall ok\nstart\n'
        t.command('/new', 'New empty session')
        t.command('/plan inspect service', 'Plan revision 1')
        t.command('/mcp start', 'Plan mode is read-only')
        assert log.read_text() == 'start\ncall ok\nstart\n'
        t.send(b'/quit\r')
        t.finish()
    finally:
        t.close()
    if saved:
        with history(work, home) as db:
            live, resources = db.execute('SELECT live,resources FROM task_state WHERE task=1').fetchone()
            assert not live and 'MCP local stopped' in resources, resources
            assert not db.execute("SELECT 1 FROM records WHERE instr(body, 'mcp_server.py') OR instr(body, 'SECRET_META')").fetchall()


def failed_followup(work, home, saved):
    t = Terminal(work, arguments=['--demo', '--jobs', '--mcp', service()], home=home, dimensions=(45, 112))
    try:
        if saved:
            t.command('/sessions enable', 'plaintext')
            t.command('/sessions on', 'Session saving enabled')
        tool(t, 1, 'start_process', {'argv': ['sleep', '60'], 'cwd': '.', 'pty': False})
        job = current(t)
        child = t.sleep_child()
        start(t, True)
        t.command('ordinary follow-up', 'COMPLETED   Run 2')
        assert current(t) == job and not reaped(child)
        if saved:
            with history(work, home) as db:
                assert db.execute('SELECT live FROM task_state').fetchone() == (2,)

        # The next turn fails before USER publication. Neither inspecting
        # the resources nor leaving the task should be needed to stop them.
        (work / 'AGENTS.md').write_bytes(b'invalid\x00rules')
        t.command('not submitted', 'FRONTEND FAILURE')
        t.wait(b'Workspace file is not NUL-free UTF-8')
        assert reaped(child), 'unusable conversation left a child running'
        if saved:
            with history(work, home) as db:
                assert db.execute('SELECT count(*) FROM turns').fetchone() == (2,)
                live, resources = db.execute('SELECT live,resources FROM task_state').fetchone()
                assert not live and 'MCP local stopped' in resources, resources
                assert job + ' ended' in resources and 'cleanup=done' in resources, resources
        t.command('/jobs', 'cleanup=done')
        screen(t, job + ' ended')
        t.command('/mcp', 'MCP    local')
        page = screen(t, 'MCP    local', 'stopped')
        assert re.search(r'MCP\s+local\s+stdio\s+\S+\s+stopped', page), page
        assert (work / 'trace').read_text() == 'start\n'
        t.command('/new', 'New empty session')
        t.command(f'/jobs stop {job}', 'Unknown or expired')
        t.send(b'/quit\r')
        t.finish()
    finally:
        t.close()


def cli(work, home):
    import sqlite3
    from tui_login import prompt, returned
    t = Terminal(home, arguments=[])
    try:
        prompt(t)
        returned(t, b'Signed in to Codex')
        t.send(b'/quit\r')
        t.finish()
    finally:
        t.close()
    for mode in ('deny', 'unsupported', 'ok'):
        store = home / mode
        store.mkdir(mode=0o700)
        args = ['run', '--model', 'gpt-6.3-astra', '--workspace', str(work), '--allow-read', '--allow-exec',
                '--requests', '2', '--store', str(store), '--mcp', service(mode), '--', 'RECONCILE-mcp']
        t = Terminal(home, arguments=args, ready=False)
        try:
            t.wait(b'anything else denies: ')
            assert b'Start local MCP' in t.data and b'mcp_server.py' in t.data
            mark = len(t.data)
            t.send(b'no\n' if mode == 'deny' else b'yes\n')
            if mode == 'ok':
                t.wait(b'anything else denies: ', mark)
                assert b'tool=mcp__local__echo' in t.data[mark:] and b'realwire' in t.data[mark:]
                t.send(b'yes\n')
            t.finish(0 if mode == 'ok' else 1, initialized=False)
            if mode == 'ok':
                assert b'Evidence checked' in t.data and b'SECRET_META' not in t.data
            else:
                assert b'No inference sent' in t.data
        finally:
            t.close()
        if mode != 'deny':
            with sqlite3.connect(next(store.glob('*.sqlite3'))) as db:
                used = 2 if mode == 'ok' else 0
                assert db.execute('SELECT granted,charged,http,live FROM task_state').fetchone() == (2,used,used,0)
                assert not db.execute("SELECT 1 FROM records WHERE instr(body,'mcp_server.py')").fetchall()
    assert (work/'trace').read_text() == 'start\nstart\ncall realwire\n'


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix='mu-mcp-') as tmp:
        home = Path(tmp).resolve()
        work = home / 'work'
        work.mkdir()
        # Keep the reviewed command independent of checkout path wrapping.
        shutil.copy(Path(__file__).with_name('mcp_server.py'), work)
        if '--cli' in sys.argv:
            cli(work, home)
        else:
            exercise(work, home, '--saved' in sys.argv)
            failed = home / 'failed'
            failed.mkdir()
            shutil.copy(work / 'mcp_server.py', failed)
            failed_followup(failed, home, '--saved' in sys.argv)
    print('mcp passed')
