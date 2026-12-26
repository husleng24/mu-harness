#!/usr/bin/env python3
"""Task jobs survive ordinary turns and never reattach across restart."""
import json
import os
from pathlib import Path
import re
import signal
import sys
import tempfile
import time

sys.dont_write_bytecode = True
from tui_layout import frame
from tui_pty import Terminal
from tui_shell import review
from tui_history import history, stored_text


def screen(term, *parts):
    return frame(term, 45, 112, lambda s: all(p in s for p in parts))


def open_ui(work, home):
    return Terminal(work, arguments=['--demo', '-C', str(work), '--jobs'], home=home, dimensions=(45, 112))


def tool(term, run, name, params, allow=True):
    mark = len(term.data)
    term.send(f'tool {name} {json.dumps(params)}\r'.encode())
    answer = term.approval(run, mark)
    term.send((answer if allow else b'no') + b'\r')
    term.wait(f'{"COMPLETED" if allow else "REFUSED"}   Run {run}'.encode(), mark)


def current(term):
    term.send(b'/jobs\r')
    page = screen(term, 'Task jobs', 'running')
    return re.findall(r'\b([a-f0-9]{16}) running\b', page)[-1]


def pipes(work, home, saved):
    term = open_ui(work, home)
    try:
        if saved:
            term.command('/sessions enable', 'plaintext')
            term.command('/sessions on', 'Session saving enabled')
        tool(term, 1, 'start_process', {'argv': ['cat'], 'cwd': '.', 'pty': False})
        job = current(term)
        term.send(f'/jobs input {job} USER_LOCAL_ONLY\r'.encode())
        frame(term, 45, 112, lambda s: 'Task jobs' in s and ('queued=16' in s or 'stdout=16' in s))
        term.command('hello', 'COMPLETED   Run 2')
        term.command(f'/jobs read {job} stdout 0', 'USER_LOCAL_ONLY')
        assert job == current(term)
        tool(term, 3, 'send_job_input', {'job': job, 'text': 'SECOND_LINE\n', 'eof': True})
        time.sleep(0.08)
        term.command(f'/jobs read {job} stdout 16', 'SECOND_LINE')
        screen(term, 'ended', 'exit=0')
        tool(term, 4, 'read_job', {'job': job, 'stream': 'stdout', 'offset': 16, 'limit': 60})
        screen(term, 'SECOND_LINE')
        term.command('/new', 'New empty session')
        term.command(f'/jobs stop {job}', 'Unknown or expired')
        term.send(b'/quit\r')
        term.finish()
    finally:
        term.close()
    if saved:
        with history(work, home) as db:
            live, resources = db.execute('SELECT live,resources FROM task_state').fetchone()
            assert not live and job in resources and 'exit=0' in resources, resources
            assert not db.execute("SELECT 1 FROM records WHERE instr(body, 'USER_LOCAL_ONLY')").fetchall()
            assert 'USER_LOCAL_ONLY' not in resources


def foreground(work, home, saved):
    """Only foreground execution is enabled. Compare evidence across separate Runs."""
    term = Terminal(work, arguments=['--demo', '-C', str(work)], home=home, dimensions=(45, 112))
    script = {'command': 'printf x >> calls; cat input >&2', 'cwd': '.'}
    ids = []
    try:
        if saved:
            term.command('/sessions enable', 'plaintext')
            term.command('/sessions on', 'Session saving enabled')
        term.command('tool start_process {}', 'Tool unavailable')
        term.command('/jobs start touch forbidden', 'Use /jobs enable')
        for run, marker in enumerate(('GOLD', 'BLUE'), 2):
            (work/'input').write_bytes(b'.'*3800 + b'FAIL=' + marker.encode() + b'.'*1200)
            tool(term, run, 'bash', script)
            term.send(b'/jobs\r')
            page = frame(term, 45, 112, lambda s: s.count('Foreground log') == run-1)
            handles = re.findall(r'Foreground log +([0-9a-f]{16}) ended', page)
            assert len(handles) == run-1 and handles[1:] == ids and handles[0] not in ids, page
            ids = handles
        # No workspace path, including one named after the handle, is trusted.
        # A failed command blocks further effects, not an approved log read.
        tool(term, 4, 'bash', {'command': f'echo FAIL=FAKE > {ids[1]}; rm input; exit 7', 'cwd': '.'})
        assert (work/ids[1]).read_bytes() == b'FAIL=FAKE\n' and not (work/'input').exists()
        assert b'FAIL=GOLD' not in term.data and b'FAIL=BLUE' not in term.data
        query = {'job': ids[1], 'stream': 'stderr', 'offset': {'from': 0, 'find': 'FAIL='}, 'limit': 9}
        mark = len(term.data)
        tool(term, 5, 'read_job', query)
        term.wait(b'FAIL=GOLD', mark)
        tool(term, 6, 'read_job', dict(query, job=ids[0]), allow=False)
        assert b'FAIL=BLUE' not in term.data
        assert (work/'calls').read_bytes() == b'xx' and not (work/'forbidden').exists()
        term.command('/new', 'New empty session')
        term.command(f'/jobs read {ids[1]} stderr 3800', 'Unknown or expired')
        term.command('/jobs enable', '/jobs input')
        term.send(b'/quit\r')
        term.finish()
    finally:
        term.close()
    if saved:
        with history(work, home) as db:
            records = [stored_text(r[0]) for r in db.execute("SELECT body FROM records WHERE kind='observation'")]
            assert not any('FAIL=BLUE' in text for text in records)
            page, = [json.loads(text) for text in records if 'FAIL=GOLD' in text]
            assert page['job'] == ids[1] and page['exit_code'] == 0 and page['matched']
            assert (page['start'], page['next'], page['end']) == (3800, 3809, 5009)
            assert db.execute('SELECT live,resources FROM task_state').fetchone() == (0, '')


def local_pty(work, home):
    term = open_ui(work, home)
    try:
        answer = review(term, '/jobs pty cat')
        term.send(answer + b'\r')
        page = screen(term, 'running pty')
        job = re.search(r'\b([a-f0-9]{16}) running pty\b', page)[1]
        term.send(f'/jobs input {job} PTY_INPUT\r'.encode())
        time.sleep(0.08)
        term.command(f'/jobs read {job} stdout 0', 'PTY_INPUT')
        term.command(f'/jobs stop {job}', 'ended pty')
        term.send(f'/jobs forget {job}\r'.encode())
        frame(term, 45, 112, lambda s: 'Task jobs' in s and job not in s)
        term.command(f'/jobs read {job} stdout 0', 'Unknown or expired')
        term.send(b'/quit\r')
        term.finish()
    finally:
        term.close()


def orphan(work, home):
    # EOF after killing the owner lets cat exit on its own. The next
    # instance cannot infer that fact from the last durable status.
    term = open_ui(work, home)
    try:
        term.command('/sessions enable', 'plaintext')
        term.command('/sessions on', 'Session saving enabled')
        term.command('begin', 'COMPLETED   Run 1')
        answer = review(term, '/jobs start cat')
        term.send(answer + b'\r')
        page = screen(term, 'running pipes')
        job = re.search(r'\b([a-f0-9]{16}) running pipes\b', page)[1]
        os.kill(term.pid, signal.SIGKILL)
        os.waitpid(term.pid, 0)
        term.status = 1
    finally:
        term.close()
    term = open_ui(work, home)
    try:
        term.command('/resume 1', 'Unconfirmed resources')
        screen(term, job)
        term.command('/resume send attempt', 'reconcile unconfirmed')
        term.send(b'\x15')
        term.command('/sessions review 1 1 0', 'Verify cleanup manually')
        term.command('/sessions review 1 1 0 confirm', 'Reconciliation recorded')
        term.command('/resume 1', 'Resume session #1')
        term.command('/resume send continue', 'COMPLETED   Run 1')
        term.command(f'/jobs stop {job}', 'Unknown or expired')
        term.send(b'/quit\r')
        term.finish()
    finally:
        term.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix="mu-tui-jobs-") as tmp:
        base = Path(tmp)
        for name, test in [('task', pipes), ('logs', foreground), ('terminal', local_pty), ('restart', orphan)]:
            dest = base / name
            dest.mkdir()
            if test in (pipes, foreground):
                test(dest, base, '--saved' in sys.argv)
            elif test != orphan or '--saved' in sys.argv:
                test(dest, base)
    print('TUI jobs passed')
