"""Measure two offline child reads and a saved check using the real workbench."""
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

if len(sys.argv) != 2 or not __debug__:
    raise SystemExit("Usage: python3 -B benchmarks/task.py BUILD/mu")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))

from tui_agents import batch, task
from tui_history import command, exit_tui, history, history_directory, run, stored_text
from tui_jobs import screen


def peak_kib(pid):
    if sys.platform != 'linux':
        return None
    status = Path(f'/proc/{pid}/status').read_text()
    return int(re.search(r'^VmHWM:\s+(\d+) kB$', status, re.MULTILINE)[1])


def measure(home, slots, flip):
    work = home / 'work'
    work.mkdir()
    values = ('second', 'first') if flip else ('first', 'second')
    for path, value in zip(('a', 'b'), values):
        (work / path).write_text(value)
    (work / 'ref').write_text('first')
    options = ['--save-snapshots', '--requests', '7']
    options.extend(['--agents'] if slots == 1 else ['--parallel', '2'])
    t = run(work, home, options)
    try:
        command(t, '/sessions enable', 'preimages saved')
        command(t, '/sessions on', 'Session saving enabled')
        mark, shown = batch(t, 1, task('read a'), task('read b'))
        assert f'slots={slots}' in shown and 'reserve=4' in shown
        t.wait(b'COMPLETED   Run 1', mark)
        command(t, '/agents', 'charged=6')
        screen(t, 'first', 'second', 'remaining=1', 'reserved=0')
        verdict = 'FAIL' if flip else 'PASS'
        command(t, '/check a ref', 'snapshot=' + verdict)
        peak = peak_kib(t.pid)
        exit_tui(t)
    finally:
        t.close()

    directory = history_directory(work, home)
    disk = sum(p.stat().st_size for p in directory.iterdir() if p.is_file())
    with history(work, home) as db:
        grant, spent, held, http, evidence = db.execute(
            'SELECT granted,charged,held,http,length(snapshot) FROM task_state').fetchone()
        assert (grant, spent, held, http) == (7, 6, 0, 0) and evidence
        user, = db.execute("SELECT body FROM records WHERE kind='user'").fetchall()
        observation, = db.execute(
            "SELECT body FROM records WHERE kind='observation' AND published=1").fetchall()
        result = stored_text(observation[0])
        children = json.loads(result)['children']
        assert len(children) == 2
        for child, value in zip(children, values):
            assert child['completed'] and child['used'] == 2 and not child['verified']
            assert value in child['answer']

    t = run(work, home, options)
    try:
        command(t, '/resume 1', 'snapshot=' + verdict)
        (work / 'a').write_text('external change')
        command(t, '/resume 1', 'snapshot=UNKNOWN')
        screen(t, 'history=' + verdict, 'drift=yes')
        exit_tui(t)
    finally:
        t.close()

    return dict(slots=slots, check=verdict, after_edit='UNKNOWN', granted=grant,
                charged=spent, dispatch_approvals=1, http=http, peak_kib=peak,
                store_bytes=disk, snapshot_bytes=evidence, user_bytes=len(stored_text(user[0]).encode()),
                observation_bytes=len(result.encode()))


for iteration in range(4):
    for count in ((1, 2) if iteration % 2 == 0 else (2, 1)):
        with TemporaryDirectory(prefix='mu-task-') as path:
            print(json.dumps(measure(Path(path).resolve(), count, iteration % 2)), flush=True)
