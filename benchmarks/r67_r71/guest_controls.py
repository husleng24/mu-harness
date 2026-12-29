"""Trusted synthetic model in one disconnected KVM boot. No service access."""
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time

sys.path[:0] = ['/src/app/runtime', '/src/benchmarks']
import supervisor
from check_execution import freeze, isolated
from check_launch import launch
from check_delivery import export, rebuild
from r67_r71 import model_wire

BUILD = Path('/tmp/r67')
CHECK = ('cc -std=c99 -Wall -Werror -Iinclude mukernel/mu.c tests/test_mukernel.c '
         '-o /scratch/check && /scratch/check && echo PASS')
FILES = ['mukernel/mu.c', 'tests/test_mukernel.c', 'tests/check.h', 'include/mu.h', 'include/mu_bytes.h']
TARGETS = {'mukernel/mu.c': 'mu.h', 'include/mu.h': 'mu_bytes.h'}
USER = b'/* Keep this user line. */\n'


def require(ok, name):
    if not ok:
        print('R67 failed', name, flush=True)
        raise ValueError(name)


def build():
    for args in (['cmake', '-S', '/src', '-B', str(BUILD), '-G', 'Unix Makefiles',
                  '-DCMAKE_BUILD_TYPE=Release', '-DMU_BUILD_DEEPSEEK=ON', '-DMU_BUILD_STORE=ON',
                  '-DMU_BUILD_TESTS=OFF'],
                 ['cmake', '--build', str(BUILD), '--target', 'mu', '--parallel', '4'],
                 ['python3', '-IBS', '/src/benchmarks/r67_r71/model_wire.py', str(BUILD)]):
        result = subprocess.run(['/usr/bin/setpriv', '--nnp', *args], user=1000, group=1000, extra_groups=[],
                                env=supervisor.ENV, cwd='/tmp', stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
        if result.returncode:
            for line in result.stdout.decode(errors='replace').splitlines()[-12:]:
                if 'error' in line.lower() or 'line ' in line:
                    print('R67', ''.join(c for c in line if c.isascii() and (c.isalnum() or c in ' .,:/-_'))[:160])
            raise ValueError('build')
        print('R67 built', args[0], flush=True)
    print('R67 binary', sha256((BUILD/'mu-study').read_bytes()).hexdigest(), flush=True)


def inputs(work, target):
    work.mkdir(mode=0o700)
    for name in FILES:
        raw = (Path('/src')/name).read_bytes()
        if name == target:
            raw = raw.replace(b'#include "'+TARGETS[target].encode()+b'"', b'#include "mu_missing.h"', 1)
        path = work/name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(USER+raw)
    for path in [work, *work.rglob('*')]:
        os.chown(path, 1000, 1000)


def policy(history):
    if not history:
        return 'bash', dict(cwd='.', command=CHECK)
    last = history[-1]
    if last['status'] == 'denied':
        return 'denied'
    report = json.loads(last['output'])
    if last['status'] == 'error':
        require(report.get('checked') and report['error'] == 'process_exit', 'unconfirmed')
        for name in TARGETS:
            if any(line.startswith(name+':') and 'mu_missing.h' in line
                   for line in report['stderr'].splitlines()):
                return 'read_file', dict(path=name, offset=0, length=256)
    elif report.get('path') in TARGETS and 'mu_missing.h' in report.get('content', ''):
        name = report['path']
        return 'apply_edits', dict(path=name, edits=[dict(old_text='mu_missing.h', new_text=TARGETS[name])])
    elif report.get('applied'):
        return 'bash', dict(cwd='.', command=CHECK)
    elif report.get('exit_code') == 0 and report.get('stdout', '').endswith('PASS\n'):
        return 'verified'
    raise ValueError('unrecognized feedback')


def reply(step, seq):
    message = dict(role='assistant')
    if isinstance(step, str):
        message.update(content=step)
    else:
        name, args = step
        message.update(content=None, reasoning_content='check result',
                       tool_calls=[dict(type='function', id='call'+str(seq),
                                        function=dict(name=name, arguments=json.dumps(args)))])
    choice = dict(index=0, message=message, finish_reason='stop' if isinstance(step, str) else 'tool_calls')
    return json.dumps(dict(id='synthetic'+str(seq), choices=[choice])).encode()


def run(work, store, deny=None, interrupt=None, resume=False):
    events = []
    deadline = time.monotonic()+120
    def exchange(seq, body):
        if seq == interrupt and not resume:
            return 500, b'{}'
        messages = json.loads(body)['messages']
        obs = []
        for m in messages:
            if m['role'] == 'tool':
                obs.append(json.loads(m['content']))
            elif m['role'] == 'user':
                user = json.loads(m['content'])
                obs.extend(v for v in user.get('records', []) if v['kind'] == 'observation')
                if resume and seq == 1:
                    obs.extend(dict(status=r['status'], output=r['body']) for r in user['handoff']
                               if r['kind'] == 'observation' and r['published'])
        return 200, reply(policy(obs), seq)

    def model(fd):
        env = dict(MU_DEEPSEEK_API_KEY='mu-r67-synthetic', MU_R67_MODEL_FD=str(fd))
        return env, lambda sock: model_wire.step(sock, exchange, events, deadline=deadline)

    def approve(item, digest):
        if item['tool'] == 'bash':
            require(item['args'] == dict(cwd='.', command=CHECK), 'unexpected command')
        else:
            require(item['tool'] == 'apply_edits' and item['args']['path'] in TARGETS, 'unexpected edit')
        return item['tool'] != deny

    rc, answer, diagnostic = launch(BUILD/'mu-study', work, store, 'Repair the build and test it.',
                                    approve, model='deepseek-flash', requests=8, max_tokens=8192, timeout_ms=30000,
                                    deadline=deadline, handoff=1 if resume else None,
                                    observe=events.append, model_channel=model)
    votes = [e['tool'] for e in events if e['kind'] == 'vote' and e['allowed']]
    print('R67 result', rc, len(events), len(votes), flush=True)
    if rc and not interrupt:
        for line in diagnostic.decode('ascii', 'ignore').splitlines()[-5:]:
            print('R67 diagnostic', ''.join(c for c in line if c.isalnum() or c in ' .,:/-_=')[:180], flush=True)
    if interrupt and not resume:
        require(rc == 1 and b'--handoff 1' in diagnostic and b'status=500' in diagnostic, 'handoff')
    else:
        require(rc == 0 and answer.strip() == (b'denied' if deny else b'verified'), 'terminal')
    return votes


@contextmanager
def task(target):
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        base.chmod(0o755)
        work, store = base/'work', base/'store'
        inputs(work, target)
        store.mkdir(mode=0o700)
        os.chown(store, 1000, 1000)
        yield work, store, freeze(work)


def rows(store):
    with closing(sqlite3.connect((store/'memory.sqlite3').as_uri()+'?mode=ro', uri=True)) as db:
        return db.execute("""SELECT a.kind,a.reviewed,r.published,r.status,r.body FROM attempts a
                 JOIN records r ON r.run=a.run AND r.stream=a.stream AND r.idx=a.first_idx AND r.request=a.request
                 WHERE a.stream=0 AND r.kind='observation' ORDER BY a.run,a.request""").fetchall()


def retest(snap):
    with isolated(snap, '.', CHECK, time.monotonic()+30, None) as (code, out, err):
        if code:
            require(b'mu_missing.h' in err, 'compile failed elsewhere')
        else:
            require(out.endswith(b'PASS\n'), 'test command')
    return code


def repair(target, interrupt=None):
    with task(target) as (work, store, initial):
        before = retest(initial)
        require(before > 0, 'reproduce')
        votes = run(work, store, interrupt=interrupt)
        if interrupt:
            require(votes == (['bash'] if interrupt == 2 else ['bash', 'apply_edits']), 'interruption phase')
            votes += run(work, store, resume=True)
        require(votes == ['bash', 'apply_edits', 'bash'], 'repeated or missing grants')
        actual = rows(store)
        require([r[:4] for r in actual] == [('checked', 0, 1, 'error'), ('read', 0, 1, 'ok'),
                                          ('effect', 0, 1, 'ok'), ('effect', 0, 1, 'ok')], 'Store')
        failure, last = json.loads(actual[0][4]), json.loads(actual[-1][4])
        require(failure['checked'] and failure['exit_code'] == before and failure['error'] == 'process_exit'
                and last['exit_code'] == 0 and last['stdout'].endswith('PASS\n'), 'feedback')
        require(all((work/name).read_bytes() == USER+(Path('/src')/name).read_bytes()
                    for name in FILES), 'restored source')
        print('R67 store verified', flush=True)
        if interrupt:
            return
        dest = work.parent/'review.patch'
        require(export(initial, work, dest, lambda *args: False) is None and not dest.exists(), 'reject export')
        expected = freeze(work)
        def approve(old, new, patch):
            return (old == initial.digest and new == expected.digest and b'mu_missing.h' in patch
                    and b'+++ b/'+target.encode()+b'\n' in patch)
        frozen, delta = export(initial, work, dest, approve)
        require(dest.read_bytes() == delta and freeze(work) == frozen, 'delivery')
        rebuilt = rebuild(initial, dest.read_bytes(), frozen.digest)
        require(rebuilt.entries == frozen.entries and retest(rebuilt) == 0, 'independent rebuild')
        receipt = dict(input_sha256=initial.digest, file_sha256=sha256(target.encode()).hexdigest(),
                       policy_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                       patch_sha256=sha256(delta).hexdigest(), before=before, after=last['exit_code'],
                       rebuilt=0, error_preserved=True, settled_only_match=True, export_approved=True,
                       user_preserved=True)
        print('REPAIR', json.dumps(receipt, separators=(',', ':')), flush=True)


def refusal(deny):
    with task('mukernel/mu.c') as (work, store, initial):
        votes = run(work, store, deny=deny)
        require(votes == ([] if deny == 'bash' else ['bash']), 'unexpected approval')
        require(freeze(work) == initial and not any(r[0] == 'effect' for r in rows(store)), 'denied effect')



def boundaries():
    # These commands are fixed guest controls. No code from an outside project runs here.
    with task('mukernel/mu.c') as (work, store, initial):
        command = '''set -eu
test -z "${MU_DEEPSEEK_API_KEY-}${MU_R67_MODEL_FD-}"
test ! -e /src && test ! -e /proc && test ! -e /run && test ! -e /sys/fs/cgroup
test ! -w /workspace && test ! -w /workspace/mukernel/mu.c
test ! -e /tmp/r67 && test ! -e /etc/passwd
test -w /scratch && test -w /tmp
echo isolated > /scratch/probe
sleep 30 </dev/null >/dev/null 2>&1 &
echo OK'''
        with isolated(initial, '.', command, time.monotonic()+12, None) as result:
            require(result == (0, b'OK\n', b''), 'visibility')
        require(not supervisor.ROOT.exists() and not supervisor.GROUP.exists(), 'descendant cleanup')
        with isolated(initial, '.', 'test ! -e /scratch/probe', time.monotonic()+12, None) as result:
            require(result == (0, b'', b''), 'retained scratch')
        require(freeze(work) == initial, 'changed after isolation')
    print('R67 ok confinement scratch descendants', flush=True)


def fault(name):
    """Inject one fault on a real foreground action. Inspect the abandoned Store after cleanup."""
    from unittest.mock import patch
    import signal
    import check_execution as execution
    import check_launch as launcher

    script = 'echo confined > /scratch/probe; exit 7'
    if name in ('cancel', 'timeout'):
        script = 'echo active > /scratch/probe; sleep 30'
    if name == 'capacity':
        script = "printf '%65537s' x"
    # A local Bash fallback would create this marker in the CLI's writable directory.
    script = 'if [ ! -d /scratch ]; then echo forbidden > outside-marker; fi\n' + script
    attempted, torn_down = [], []
    proc_id = []
    events = []
    drive, receive = launcher._drive, execution._receive
    handle, cleanup = execution.Checks.handle, supervisor.Lease.cleanup
    def track(proc, *args):
        proc_id.append(proc.pid)
        return drive(proc, *args)
    def cleanup_control(lease):
        proof = cleanup(lease)
        require(proof['ok'], 'actual cleanup')
        torn_down.append(proof)
        return dict(proof, ok=False) if name == 'cleanup_error' else proof
    def intercept(checks, data):
        attempted.append(data[:16])
        if name == 'approval':
            data = data[:-1] + b' changed\0'
        elif name == 'drift':
            (checks.root/'tests/check.h').touch()
        elif name == 'duplicate':
            checks.seen.add(data[:16])
        elif name == 'late':
            checks.pending = (*checks.pending[:3], time.monotonic()-1)
        elif name == 'disconnect':
            checks.peer.close()
            raise ConnectionError('deliberate disconnect')
        return handle(checks, data)
    def monitor(*args):
        if name == 'cancel':
            end = time.monotonic()+5
            while not (supervisor.SLOT/'scratch/probe').exists():
                require(time.monotonic() < end, 'cancel before start')
                time.sleep(0.01)
            os.kill(proc_id[0], signal.SIGINT)
        return receive(*args)
    def exchange(seq, body):
        require(seq == 1, 'unexpected model replay')
        return 200, reply(('bash', dict(cwd='.', command=script)), seq)
    def model(fd):
        return (dict(MU_DEEPSEEK_API_KEY='mu-r67-synthetic', MU_R67_MODEL_FD=str(fd)),
                lambda sock: model_wire.step(sock, exchange, events))
    def vote(item, digest):
        return item['tool'] == 'bash' and item['args'] == dict(cwd='.', command=script)
    with task('mukernel/mu.c') as (work, store, initial):
        with patch.object(launcher, '_drive', track), patch.object(execution, '_receive', monitor), \
             patch.object(execution.Checks, 'handle', intercept), patch.object(supervisor.Lease, 'cleanup', cleanup_control):
            try:
                launch(BUILD/'mu-study', work, store, 'Run the control.', vote, model='deepseek-flash',
                       requests=2, max_tokens=8192, timeout_ms=1000 if name == 'timeout' else 15000,
                       deadline=time.monotonic()+20, observe=events.append, model_channel=model)
            except (OSError, ValueError) as exc:
                print('R67 stop', name, type(exc).__name__, flush=True)
            else:
                raise ValueError('fault was acknowledged')
        ran = name in ('cancel', 'timeout', 'capacity', 'cleanup_error')
        require(len(attempted) == 1 and len(torn_down) == int(ran), 'unexpected lease count')
        require(not supervisor.ROOT.exists() and not supervisor.GROUP.exists(), 'uncertain teardown')
        require(freeze(work).digest == initial.digest and not (work/'outside-marker').exists(), 'fallback')
        with closing(sqlite3.connect((store/'memory.sqlite3').as_uri()+'?mode=ro', uri=True)) as db:
            actual = db.execute("SELECT request,kind,reviewed FROM attempts WHERE stream=0 AND kind IN ('effect','checked')").fetchall()
            require(actual == [(2, 'effect', 0)], 'pending effect')
            require(not db.execute("SELECT 1 FROM records WHERE kind='observation' AND published=1 AND status='ok'").fetchone(),
                    'unconfirmed success')
        print('R67 fault', name, 'pending 1 clean 1', flush=True)


def main():
    supervisor.require_guest()
    require(Path('/suite').read_bytes() == b'r67\n', 'dedicated guest')
    build()
    for target in TARGETS:
        repair(target)
    print('R67 ok repairs deny_export', flush=True)
    refusal('bash')
    refusal('apply_edits')
    print('R67 ok deny_check deny_edit', flush=True)
    repair('mukernel/mu.c', 2)
    print('R67 ok resume_error', flush=True)
    repair('include/mu.h', 4)
    print('R67 ok resume_edit', flush=True)
    boundaries()
    for name in ('approval', 'drift', 'duplicate', 'late', 'disconnect', 'timeout', 'capacity', 'cleanup_error', 'cancel'):
        fault(name)
    print('R67 PASS', flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        import traceback
        print('R67 stopped', type(exc).__name__, flush=True)
        for frame in traceback.extract_tb(exc.__traceback__)[-7:]:
            print('R67 frame', Path(frame.filename).name, frame.lineno, flush=True)
        raise SystemExit(1)
