#!/usr/bin/env python3
"""Child requests consume the root allowance on the real frontend paths."""
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
from tui_history import history, run
from tui_session import composer
from tui_jobs import screen
from tui_pty import BINARY, Terminal


def task(goal, mode='read', requests=2):
    return dict(goal=goal, deliverable='evidence', mode=mode, requests=requests)


def batch(t, number, *tasks):
    mark = len(t.data)
    t.send(('tool delegate ' + json.dumps({'tasks':tasks}, separators=(',',':')) + '\r').encode())
    answer = t.approval(number, mark)
    shown = screen(t, 'Delegate ', 'Provider ', 'Read scope', 'Child 1', 'evidence')
    t.send(answer+b'\r')
    return mark, shown


def demo(work, home, saved):
    (work/'a').write_text('FROM_ONE')
    (work/'b').write_text('FROM_TWO')
    t = Terminal(work, arguments=['--demo', '--parallel', '2', '--requests','10'], home=home, dimensions=(45,112))
    try:
        if saved:
            t.command('/sessions enable','plaintext')
            t.command('/sessions on','Session saving enabled')
        mark, shown = batch(t, 1, task('read a'),task('read b'))
        assert 'Child 2' in shown and 'slots=2' in shown and 'reserve=4' in shown
        t.wait(b'COMPLETED   Run 1',mark)
        t.command('/agents','charged=6')
        screen(t, 'FROM_ONE','FROM_TWO','remaining=4','reserved=0')
        mark, _ = batch(t, 2, task('write forbidden NO'))
        t.wait(b'COMPLETED   Run 2',mark)
        assert not (work/'forbidden').exists()
        t.command('/agents','charged=10')
        screen(t, 'remaining=0', '"verified":false')
        t.command('another','Request limit reached')
        t.send(b'\x15/quit\r')
        t.finish()
    finally:
        t.close()
    if saved:
        with history(work, home) as db:
            assert db.execute('SELECT granted,charged,http,held FROM task_state').fetchone() == (10,10,0,0)
            assert db.execute("SELECT count(*) FROM attempts WHERE kind='model'").fetchone() == (4,)


def planned_task(home, saved):
    """Planning, execution, delegation and continuation share one grant."""
    work = home / 'planned'
    work.mkdir()
    (work / 'reference').write_text('FROM_PLAN')
    (work / 'other').write_text('SECOND_READ')
    options = ['--parallel', '2', '--requests', '1']
    if saved:
        options.append('--save-snapshots')
    t = run(work, home, options)
    try:
        if saved:
            t.command('/sessions enable', 'preimages saved')
            t.command('/sessions on', 'Session saving enabled')
        t.command('/plan write answer FROM_PLAN', 'Plan revision 1')
        t.command('/plan accept', 'accepted locally')
        t.command('/plan start', 'No requests left')
        t.command('/plan add 8', '8 remaining including 8 staged')
        t.command('/agents', 'granted=1 ')
        screen(t, 'charged=1 ', 'remaining=0')
        mark = len(t.data)
        t.send(b'/plan start\r')
        token = t.approval(2, mark)
        assert not (work / 'answer').exists()
        t.send(token + b'\r')
        t.wait(b'COMPLETED   Run 2', mark)
        mark, shown = batch(t, 3, task('read answer'), task('read other'))
        assert 'slots=2' in shown
        t.wait(b'COMPLETED   Run 3', mark)
        t.command('/agents', 'reserved=0')
        shown = screen(t, 'FROM_PLAN', 'SECOND_READ')
        assert 'charged=9' in shown and 'remaining=0' in shown, shown
        t.command('/check answer reference', 'snapshot=PASS')
        if saved:
            t.send(b'/quit\r')
            t.finish()
            t.close()
            t = run(work, home, options)
            t.command('/resume 1', 'snapshot=PASS')
            t.command('/resume send read answer', 'Request limit reached')
            assert composer(screen(t, 'Request limit reached'))[1] == ['/resume send read answer']
            t.send(b'\x15')
            t.command('/resume add 2', 'Additional requests proposed')
            t.command('/resume send read answer', 'COMPLETED   Run 1')
        else:
            t.command('/continue', 'Continue task')
            t.command('/continue send read answer', 'Request limit reached')
            t.command('/continue 2', '2 added on confirmation')
            t.command('/continue send read answer', 'COMPLETED   Run 4')
        t.command('/agents', 'charged=11')
        screen(t, 'granted=11', 'remaining=0')
        t.command('/checks', 'snapshot=PASS')
        (work / 'answer').write_text('external change')
        t.command('/checks', 'snapshot=UNKNOWN')
        screen(t, 'history=PASS', 'drift=yes')
        t.send(b'/quit\r')
        t.finish()
    finally:
        t.close()
    if saved:
        with history(work, home) as db:
            assert db.execute('SELECT planning,granted,charged,http,held FROM task_state').fetchall() == [(0,11,11,0,0)]
            assert db.execute('SELECT count(*) FROM turns').fetchone() == (4,)


def cli(work, home):
    from tui_login import prompt, returned
    t = Terminal(home, arguments=[])
    try:
        prompt(t)
        returned(t,b'Signed in to Codex')
        t.send(b'/quit\r')
        t.finish()
    finally:
        t.close()
    (work/'a').write_text('FROM_ONE')
    (work/'b').write_text('FROM_TWO')
    for scenario in ('agents','crash'):
        store = home / scenario
        store.mkdir(mode=0o700)
        args = ['run','--model','gpt-6.3-astra','--workspace',str(work),'--allow-read','--requests','7',
                '--store',str(store),'--parallel','2','--','RECONCILE-'+scenario]
        t = Terminal(home,arguments=args,ready=False)
        try:
            t.wait(b'anything else denies: ')
            assert b'reserve=5' in t.data and b'gpt-6.3-astra' in t.data and b'Child 2' in t.data
            t.send(b'yes\n')
            if scenario == 'crash':
                deadline = time.monotonic()+5
                while not (home/'child-waiting').exists():
                    t.pump()
                    assert t.status is None and time.monotonic()<deadline, t.data[-1300:]
                os.kill(t.pid,signal.SIGKILL)
                os.waitpid(t.pid,0)
                t.status = 1
            else:
                t.finish(0, initialized=False)
                assert b'child_http_attempts=4' in t.data and b'model_http_attempts=6' in t.data
                assert b'Evidence checked' in t.data and b'charged=6 reserved=0 remaining=1 known_http=6' in t.data
        finally:
            t.close()
        with sqlite3.connect(next(store.glob('*.sqlite3'))) as db:
            expected = (1,0,5) if scenario=='crash' else (6,6,0)
            assert db.execute('SELECT charged,http,held FROM task_state').fetchone() == expected
            assert db.execute("SELECT count(*) FROM attempts WHERE kind='model'").fetchone() == ((1 if scenario=='crash' else 2),)
        result = subprocess.run([BINARY,'report',str(store),'--workspace',str(work),'--allow-read'],
                                env={'PATH':'/usr/bin:/bin','HOME':str(home)},capture_output=True,check=True)
        assert b'charged=6 remaining=1' in result.stdout
        assert (b'unresolved_effect' in result.stderr) == (scenario=='crash')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='mu-children-') as tmp:
        home = Path(tmp).resolve()
        work = home/'work'
        work.mkdir()
        if '--cli' in sys.argv:
            cli(work,home)
        else:
            demo(work,home,'--saved' in sys.argv)
            planned_task(home, '--saved' in sys.argv)
    print('children passed')
