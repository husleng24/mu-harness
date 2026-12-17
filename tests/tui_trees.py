#!/usr/bin/env python3
"""Exercise real Git worktrees and separate PTY approvals without a provider."""
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
from tui_agents import batch, task
from tui_history import history
from tui_jobs import screen
from tui_pty import BINARY, Terminal, reaped
from worktrees import git, repository


def preview(t, action):
    t.command('/trees '+action, 'WORKTREE REVIEW')
    shown = screen(t, 'confirm tree ', 'Selected file', 'Index unchanged')
    return re.search(r'confirm tree [0-9a-f]{16}', shown)[0]


def cli(work, home, area, child):
    flags = ['tree', str(area), '--workspace', str(work), '--allow-read', '--allow-exec']
    env = {'PATH':'/usr/bin:/bin','HOME':str(home)}
    result = subprocess.run([BINARY, *flags], env=env, check=True, capture_output=True)
    assert child.encode() in result.stdout
    (area/child/'new file').write_text('added')
    args = flags+['--allow-write','apply',child,'new file']
    result = subprocess.run([BINARY, *args], input=b'yes\n', env=env, capture_output=True)
    assert result.returncode == 1 and not (work/'new file').exists()
    for cmd, reply, rc in [(args,b'no\n',1),(args,b'yes\n',0),
                           (flags+['--allow-write','remove',child],b'yes\n',0)]:
        if cmd[-2] == 'remove':
            (area/child/'new file').unlink()
            git(area/child,'restore','shared file')
        t = Terminal(home, arguments=cmd, ready=False)
        try:
            t.wait(b'anything else denies: ')
            assert b'Git worktrees' in t.data and child.encode() in t.data
            t.send(reply)
            t.finish(rc, initialized=False)
            if rc:
                assert not (work/'new file').exists()
            else:
                assert (work/'new file').read_text() == 'added'
        finally:
            t.close()
    assert not (area/child).exists()


def cancellation(home):
    work, area = repository(home)
    t = Terminal(work, arguments=['--demo','--worktrees',str(area),'--requests','7'],
                 home=home, dimensions=(45,112))
    try:
        cmd = dict(argv=['/bin/sh','-c','echo $$ > marker; exec sleep 30'], cwd='.')
        _, shown = batch(t,1,task('tool run_process '+json.dumps(cmd),'write'),
                         task('write late unexpected','write'))
        assert 'slots=1' in shown
        first,second = re.findall(r'id=([a-f0-9]{16}-[12])',shown)
        shown = screen(t,'Checkout ','Child '+first,'run_process','yes 1:')
        t.send(re.search(r'yes 1:\d+ [a-f0-9]{16}',shown)[0].encode()+b'\r')
        marker = area/first/'marker'
        deadline = time.monotonic()+6
        while not marker.exists() or not marker.stat().st_size:
            t.pump()
            assert t.status is None and time.monotonic()<deadline, t.data[-1300:]
        child = int(marker.read_text())
        mark = len(t.data)
        t.send(b'\x1b')
        t.wait(b'CANCELLED',mark)
        assert reaped(child) and not (area/second/'.git').exists()
        assert not (work/'marker').exists() and not (work/'late').exists()
        t.command('/agents','reserved=0')
        report = ''.join(row.strip() for row in screen(t, 'Grants include child requests').splitlines())
        assert 'cancelled in queue' in report and '"cancelled":true' in report and 'charged=2' in report, report
        t.send(b'/quit\r')
        t.finish()
    finally:
        t.close()


def run(home, saved, command):
    work, area = repository(home)
    base = git(work,'rev-parse','HEAD')
    index = git(work,'diff','--cached')
    args = ['--demo', '--worktrees', str(area), '--include', 'shared file', '--parallel', '2',
            '--agents','--requests','10']
    if saved:
        args.append('--save-snapshots')
    t = Terminal(work, arguments=args, home=home, dimensions=(45,112))
    try:
        if saved:
            t.command('/sessions enable','plaintext')
            t.command('/sessions on','Session saving enabled')
        goals = [task('tool write_file '+json.dumps(dict(path='answer',content=x,overwrite=True)), 'write')
                 for x in ['one','two']]
        mark, shown = batch(t,1,*goals)
        assert base in shown and 'my draft' in shown and 'untracked' in shown, shown
        ids = re.findall(r'id=([a-f0-9]{16}-[12])',shown)
        assert len(ids)==2
        shown = screen(t, 'Checkout ', 'Child ', 'write_file', 'No sandbox', 'yes 1:')
        first = re.search(r'yes 1:\d+ [a-f0-9]{16}',shown)[0].encode()
        accept, deny = ids if 'Child '+ids[0] in shown else ids[::-1]
        assert 'Child '+accept in shown
        t.send(first+b'\r')
        shown = screen(t, 'Checkout ', 'Child '+deny, 'yes 1:')
        second = re.search(r'yes 1:\d+ [a-f0-9]{16}',shown)[0].encode()
        assert all(a != b for a,b in zip(first.split()[1:], second.split()[1:]))
        mark = len(t.data)
        t.send(first+b'\r')
        t.wait(b'COMPLETED   Run 1',mark)
        t.command('/agents','charged=6')
        report = ''.join(row.strip() for row in screen(t,'Grants include child requests').splitlines())
        assert all(s in report for s in ('"denied":1', 'applied', '"verified":false', base)), report
        value = ['one','two'][ids.index(accept)]
        assert (area/accept/'answer').read_text() == value
        assert (area/deny/'answer').read_text() == 'before'
        assert all((area/x/'shared file').read_text() == 'my draft' for x in ids)
        assert (work/'answer').read_text() == 'before'
        t.command('/check answer reference','snapshot=PASS')
        t.command('/trees','Git worktrees')
        screen(t, accept, deny, 'Included file', 'answer')
        action = 'apply '+accept+' answer'
        old = preview(t, action)
        t.command('no', 'Worktree operation declined')
        current = preview(t,action)
        assert old != current
        t.command(old,'Worktree operation declined')
        assert (work/'answer').read_text() == 'before'
        t.command(preview(t, action), '"applied":true')
        assert (work/'answer').read_text() == value
        t.command('/checks', 'snapshot=UNCHECKED')
        t.command('/check answer reference','snapshot=FAIL')
        t.command('/diff answer','net=modified')
        screen(t, 'replacements=1','durable=yes','before',value)
        git(area/deny,'restore','shared file')
        assert not git(area/deny,'status','--porcelain')
        for flag in ('assume-unchanged','skip-worktree'):
            git(area/deny,'update-index','--'+flag,'answer')
            (area/deny/'answer').write_text('invisible to git')
            assert not git(area/deny,'status','--porcelain')
            t.command('/trees remove '+deny,'hidden or unmerged')
            assert (area/deny/'answer').read_text() == 'invisible to git'
            git(area/deny,'update-index','--no-'+flag,'answer')
            git(area/deny,'restore','answer')
        t.send(b'/quit\r')
        t.finish()
    finally:
        t.close()
    if saved:
        with history(work,home) as db:
            assert db.execute('SELECT live, gap, length(snapshot)>0 FROM task_state').fetchone() == (0,0,1)
        t = Terminal(work, arguments=args, home=home, dimensions=(45,112))
        try:
            t.command('/trees','Git worktrees')
            screen(t, accept, deny, 'answer')
            t.command('/resume 1','/resume send')
            t.command('/resume send read answer','COMPLETED   Run')
            t.command('/diff answer','net=modified')
            screen(t, 'replacements=1','snapshot=FAIL','before',value)
            t.send(b'/quit\r')
            t.finish()
        finally:
            t.close()
    if command:
        cli(work,home,area,deny)
    assert git(work,'rev-parse','HEAD') == base and git(work,'diff','--cached') == index
    assert (work/'shared file').read_text() == 'my draft'
    assert (work/'untracked').read_text() == 'unsaved'


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='mu-tree-pty-') as tmp:
        run(Path(tmp).resolve(),'--saved' in sys.argv,'--cli' in sys.argv)
    with tempfile.TemporaryDirectory(prefix='mu-tree-cancel-') as tmp:
        cancellation(Path(tmp).resolve())
    print('tree approvals passed')
