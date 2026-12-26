"""Offline one-shot application, real terminal consent, real processes and local delivery."""
import json
import os
from pathlib import Path
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import unittest

from chat_budget import history
from repository import propose
from terminal import interact


class Candidate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.work = root/'inputs'
        self.dest = root/'delivery'
        self.work.mkdir(mode=0o700)
        self.dest.mkdir()
        self.source = self.work/'numbers'
        self.source.write_bytes(b'14\n28\n')
        self.oracle = self.dest/'local-only.expected'
        self.oracle.write_bytes(b'42\n')
        self.output = self.work/'answer'
        self.target = self.dest/'answer'
        self.args = [str(PEER), 'run', '--provider', 'deepseek', '--model', 'local',
                     '--workspace', str(self.work), '--allow-read', '--allow-exec', '--allow-write',
                     '--requests', '24', '--steps', '64', '--max-tokens', '1024', '--reasoning-effort', 'low',
                     '--memory', 'keep']
        self.limit = ['--isolated-output', 'answer']
        self.transfer = ['--deliver-new', str(self.dest), self.oracle.name]
        self.goal = ['--', 'Compute the sum in numbers. Write answer and report what was checked.']

    def refused(self, options):
        prior = self.target.read_bytes() if self.target.exists() else None
        r = subprocess.run(self.args + options + self.goal, input=b'', capture_output=True, timeout=8)
        self.assertEqual(self.target.read_bytes() if self.target.exists() else None, prior)
        self.assertIn(r.returncode, (1, 2))
        self.assertNotIn(b'request ', r.stdout)
        return r.stderr

    def test_requirements_before_inference(self):
        self.refused(self.transfer)
        for flag in ('--allow-read', '--allow-exec', '--allow-write'):
            self.args.remove(flag)
            self.refused(self.limit + self.transfer)
            self.args.append(flag)
        for opts in (['--jobs'], ['--agents'], ['--mcp', '{}'], ['--plan'], ['--skills'], ['--store', str(self.dest)]):
            self.refused(self.limit + opts)
        if sys.platform != 'darwin':
            self.assertIn(b'backend unavailable', self.refused(self.limit))
            return
        for name in ('../answer', 'AGENTS.md', '.git', '/', 'a/b', 'answer\n', 'x","other":"field'):
            self.refused(['--isolated-output', name])
        self.refused(self.limit + ['--deliver-new', str(self.work), 'numbers'])
        self.work.chmod(0o755)
        self.refused(self.limit)
        self.work.chmod(0o700)
        bad = self.work/'bad'
        bad.symlink_to(self.oracle)
        self.refused(self.limit)
        bad.unlink()
        os.link(self.oracle, bad)
        self.refused(self.limit)
        bad.unlink()
        self.target.write_text('initial changes')
        self.assertIn(b'No overwrite', self.refused(self.limit + self.transfer))
        self.assertEqual(self.target.read_text(), 'initial changes')
        self.target.unlink()
        self.oracle.write_bytes(b'f' * 16385)
        self.refused(self.limit + self.transfer)
        self.oracle.write_bytes(b'42\n')
        self.source.write_bytes(b'\0' * 262144)
        bad.write_bytes(b'x')
        self.refused(self.limit)
        bad.unlink()
        self.source.write_bytes(b'14\n28\n')
        for i in range(64):
            (self.work/str(i)).touch()
        self.refused(self.limit)
        for i in range(64):
            (self.work/str(i)).unlink()
        self.output.write_text('my prior draft')
        self.refused(self.limit)
        self.assertEqual(self.output.read_text(), 'my prior draft')

    def run_policy(self, policy, allow, options):
        def respond(body, turn):
            if not turn:
                tools = {t['function']['name']: t['function'] for t in body['tools']}
                self.assertIn('single process', tools['bash']['description'])
                self.assertNotIn('start_process', tools)
                user = next(m['content'] for m in body['messages'] if m['role'] == 'user')
                self.assertEqual(json.loads(user)['candidate'], dict(isolated_output='answer', other_files='read_only',
                                                                     delivery='outside_model_authority'))
            return dict(text=policy(body, turn)), None
        return interact(self.args + self.limit + options + self.goal, respond, allow, chat=True)

    def delivery(self, change='none'):
        script = dict(command="exec /usr/bin/awk '{n+=$1} END {print n}' numbers > answer", cwd='.')
        private = self.oracle.name

        def policy(body, turn):
            self.assertNotIn(private, json.dumps(body))
            self.assertNotIn(str(self.dest), json.dumps(body))
            if not turn:
                return propose('bash', script)
            last = history(body)[-1][-1]
            self.assertEqual(last['status'], 'ok')
            value = json.loads(last['output'])
            if turn == 1:
                self.assertEqual(value['exit_code'], 0)
                self.assertFalse(self.target.exists())
                return propose('read_file', dict(path='answer', offset=0, length=16))
            self.assertEqual(turn, 2)
            return 'candidate: ' + value['content'].strip()

        def allow(r):
            if r['name'] == 'bash':
                return r['args'] == script
            self.assertEqual(r['name'], 'delivery')
            self.assertIn(str(self.dest), r['preview'])
            self.assertIn('"answer"', r['preview'])
            self.assertIn('"42\\x0a"', r['preview'])
            self.assertFalse(self.target.exists())
            if change == 'source':
                self.source.write_text('10\n')
            elif change == 'output':
                self.output.write_text('wrong\n')
            elif change == 'reference':
                self.oracle.write_text('new oracle\n')
            elif change == 'conflict':
                self.target.write_text('concurrent draft')
            elif change == 'root':
                self.dest.rename(self.dest.with_name('moved'))
                self.dest.mkdir()
                self.oracle.write_text('42\n')
            return change != 'deny'

        return self.run_policy(policy, allow, self.transfer)

    @unittest.skipUnless(sys.platform == 'darwin', 'Seatbelt backend')
    def test_checked_new_file(self):
        note = self.dest/'operator.txt'
        note.write_text('uncommitted')
        run = self.delivery()
        self.assertEqual(run['exit'], 0, run['diagnostic'][-600:])
        self.assertEqual(run['answer'], 'candidate: 42')
        self.assertEqual([r['name'] for r in run['reviews']], ['bash', 'delivery'])
        self.assertIn('delivery=new_file final_check=PASS', run['diagnostic'])
        self.assertEqual(self.target.read_bytes(), b'42\n')
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(note.read_text(), 'uncommitted')
        self.assertEqual(self.source.read_bytes(), b'14\n28\n')
        self.assertNotEqual(self.target.stat().st_ino, self.output.stat().st_ino)

    @unittest.skipUnless(sys.platform == 'darwin', 'Seatbelt backend')
    def test_full_escaped_delivery(self):
        # The small mutation receipt cannot serve as the approval preview.
        self.oracle.write_bytes(b'\n' * 16384)
        script = dict(command="exec /usr/bin/awk 'BEGIN {for(i=0;i<16384;i++) print \"\"}' >answer", cwd='.')

        def policy(body, turn):
            if not turn:
                return propose('bash', script)
            self.assertEqual(history(body)[-1][-1]['status'], 'ok')
            return 'produced'

        def allow(r):
            if r['name'] == 'bash':
                return r['args'] == script
            self.assertEqual(r['name'], 'delivery')
            self.assertEqual(r['preview'].splitlines()[-1], '"' + '\\x0a' * 16384 + '"')
            return True

        run = self.run_policy(policy, allow, self.transfer)
        self.assertEqual(run['exit'], 0, run['diagnostic'][-500:])
        self.assertEqual([r['name'] for r in run['reviews']], ['bash', 'delivery'])
        self.assertEqual(self.target.read_bytes(), b'\n' * 16384)

    @unittest.skipUnless(sys.platform == 'darwin', 'Seatbelt backend')
    def test_stale_or_denied(self):
        for change in ('source', 'output', 'reference', 'conflict', 'root', 'deny'):
            with self.subTest(change=change):
                run = self.delivery(change)
                self.assertEqual(run['exit'], 1)
                self.assertEqual([r['name'] for r in run['reviews']], ['bash', 'delivery'])
                self.assertNotIn('final_check=PASS', run['diagnostic'])
                if change == 'conflict':
                    self.assertEqual(self.target.read_text(), 'concurrent draft')
                    self.target.unlink()
                else:
                    self.assertFalse(self.target.exists())
                self.output.unlink()
                self.source.write_bytes(b'14\n28\n')
                self.oracle.write_bytes(b'42\n')
        self.oracle.write_bytes(b'43\n')
        run = self.delivery()
        self.assertEqual(run['exit'], 1)
        self.assertEqual([r['name'] for r in run['reviews']], ['bash'])
        self.assertIn('candidate_check=FAIL', run['diagnostic'])
        self.assertFalse(self.target.exists())
        self.assertEqual(self.output.read_bytes(), b'42\n')

    @unittest.skipUnless(sys.platform == 'darwin', 'Seatbelt backend')
    def test_other_routes_and_approvals(self):
        edit = [dict(old_text='14', new_text='42')]
        cases = [
            ('write_file', dict(path='numbers', content='0', overwrite=True), 'error'),
            ('apply_edits', dict(path='numbers', edits=edit), 'error'),
            ('write_file', dict(path='extra', content='0', overwrite=False), 'error'),
            ('start_process', dict(argv=['/bin/echo', 'no'], cwd='.', pty=False), 'error'),
            ('bash', dict(command='printf wrongdir > answer', cwd='sub'), 'error'),
            ('bash', dict(command='printf bad > answer', cwd='.'), 'denied'),
            ('write_file', dict(path='answer', content='14\n', overwrite=False), 'ok'),
            ('apply_edits', dict(path='answer', edits=edit), 'ok')]

        def policy(body, turn):
            if turn:
                last = history(body)[-1][-1]
                self.assertEqual(last['status'], cases[turn-1][2])
            if turn == len(cases):
                self.assertEqual(self.output.read_bytes(), b'42\n')
                return 'done'
            return propose(*cases[turn][:2])

        def approve(r):
            name, args, status = cases[r['turn']-1]
            self.assertEqual((r['name'], r['args']), (name, args))
            self.assertNotEqual(status, 'error')
            return status == 'ok'

        run = self.run_policy(policy, approve, [])
        self.assertEqual(run['exit'], 0, run['diagnostic'][-500:])
        self.assertEqual([r['allowed'] for r in run['reviews']], [False, True, True])
        self.assertEqual(self.source.read_bytes(), b'14\n28\n')
        self.assertFalse((self.work/'extra').exists())
        self.assertFalse(self.target.exists())
        self.assertIn('delivery=not_requested', run['diagnostic'])

    @unittest.skipUnless(sys.platform == 'darwin', 'Seatbelt backend')
    def test_drift_during_script_review(self):
        command = dict(command='printf forbidden > answer', cwd='.')

        def policy(body, turn):
            if not turn:
                return propose('bash', command)
            # A failed Host guard denies the action without executing it.
            last = history(body)[-1][-1]
            self.assertEqual(last['status'], 'denied')
            self.assertIn('changed or inaccessible', last['output'])
            return 'done'

        def allow(r):
            self.assertEqual((r['name'], r['args']), ('bash', command))
            self.source.write_bytes(b'new user input')
            return True

        run = self.run_policy(policy, allow, [])
        self.assertEqual(len(run['reviews']), 1)
        self.assertEqual(run['exit'], 1)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.source.read_bytes(), b'new user input')
        self.assertNotIn('candidate_inputs=unchanged', run['diagnostic'])

    @unittest.skipUnless(sys.platform == 'darwin', 'Seatbelt backend')
    def test_exec_only_log(self):
        self.args.remove('--allow-write')
        script = dict(command="printf '%3000sEND' .; printf done >answer", cwd='.')

        def policy(body, turn):
            if not turn:
                self.assertEqual([t['function']['name'] for t in body['tools']], ['read_file', 'bash', 'read_job'])
                return propose('bash', script)
            last = history(body)[-1][-1]
            self.assertEqual(last['status'], 'ok')
            value = json.loads(last['output'])
            if turn == 1:
                self.assertTrue(value['stdout_truncated'])
                self.assertNotIn('END', value['stdout'])
                return propose('read_job', dict(job=value['log_job'], stream='stdout',
                                                offset={'from': 0, 'find': 'END'}, limit=3))
            self.assertEqual(turn, 2)
            return value['escaped_bytes']

        def approve(r):
            if r['name'] == 'bash':
                return r['args'] == script
            return r['name'] == 'read_job' and r['args']['limit'] == 3 and r['args']['stream'] == 'stdout'

        run = self.run_policy(policy, approve, [])
        self.assertEqual((run['exit'], run['answer']), (0, 'END'))
        self.assertEqual([r['name'] for r in run['reviews']], ['bash', 'read_job'])
        self.assertEqual(self.output.read_bytes(), b'done')
        self.assertFalse(self.target.exists())

    @unittest.skipUnless(sys.platform == 'darwin', 'Seatbelt backend')
    def test_no_unrestricted_launch_on_limit_failure(self):
        # Lower only the disposable peer's hard descriptor ceiling. The
        # trusted bootstrap cannot install 64, so it must not run the script.
        self.args[:0] = [sys.executable, '-I', '-c', 'import os,sys,resource; '
                         'resource.setrlimit(resource.RLIMIT_NOFILE,(48,48)); os.execv(sys.argv[1],sys.argv[1:])']
        command = dict(command='printf forbidden >answer', cwd='.')

        def policy(body, turn):
            if not turn:
                return propose('bash', command)
            last = history(body)[-1][-1]
            self.assertEqual(last['status'], 'error')
            self.assertIn('ulimit', json.loads(last['output'])['stderr'])
            return 'command failed'

        run = self.run_policy(policy, lambda r: r['name'] == 'bash' and r['args'] == command, self.transfer)
        self.assertEqual(run['exit'], 1, run['diagnostic'][-400:])
        self.assertEqual([r['name'] for r in run['reviews']], ['bash'])
        self.assertIn('candidate_check=UNKNOWN', run['diagnostic'])
        self.assertFalse(self.output.exists() or self.target.exists())

    @unittest.skipUnless(sys.platform == 'darwin', 'Seatbelt backend')
    def test_process_boundary(self):
        listener = socket.socket()
        self.addCleanup(listener.close)
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        # First prove that this exact Bash build and address work without the
        # profile. No external network, DNS, or provider transport is involved.
        connect = f'printf blocked >/dev/tcp/127.0.0.1/{listener.getsockname()[1]}'
        subprocess.run(['/bin/bash', '--noprofile', '--norc', '-o', 'pipefail', '-c', '--', connect],
                       cwd=self.work, env={'PATH': '/usr/bin:/bin', 'LANG': 'C', 'LC_ALL': 'C'}, check=True, timeout=4)
        listener.settimeout(2)
        with listener.accept()[0] as peer:
            peer.settimeout(2)
            self.assertEqual(peer.recv(8, socket.MSG_WAITALL), b'blocked')
        listener.setblocking(False)
        private = shlex.quote(str(self.oracle))
        flags = 'MU_TEST_SECRET'
        os.environ[flags] = 'synthetic-only'
        self.addCleanup(os.environ.pop, flags)
        cases = [
            (f'test -z "${{{flags}+present}}"', 'ok'),
            ('exec /bin/cat numbers', 'ok'),
            (f'exec /bin/cat {private}', 'error'),
            (f'printf damaged > {private}', 'error'),
            ('printf damaged > numbers', 'error'),
            ('printf denied > extra', 'error'),
            ('exec /bin/echo forbidden', 'error'),
            ('(printf child)', 'error'),
            (connect, 'error'),
            ('ulimit -n 128', 'error'),
            ('ulimit -f 512', 'error'),
            ('ulimit -t 120', 'error'),
            ('while :; do printf "%4096s" .; done > answer', 'error')]

        def policy(body, turn):
            if turn:
                last = history(body)[-1][-1]
                self.assertEqual(last['status'], cases[turn-1][1], cases[turn-1])
                value = json.loads(last['output'])
                if turn == 2:
                    self.assertEqual(value['stdout'], '14\n28\n')
                if turn == 3:
                    self.assertEqual(value['stdout'], '')
                if 3 <= turn < len(cases):
                    self.assertTrue(value['started'])
                    self.assertIn('Operation not permitted', value['stderr'])
                if turn == len(cases):
                    self.assertEqual(value['signal'], signal.SIGXFSZ)
                    self.assertFalse(value['timed_out'])
                    return 'done'
            return propose('bash', dict(command=cases[turn][0], cwd='.'))

        run = self.run_policy(policy, lambda r: r['name'] == 'bash' and r['args'] == dict(
            command=cases[r['turn']-1][0], cwd='.'), [])
        self.assertEqual(run['exit'], 0, run['diagnostic'][-500:])
        self.assertEqual(len(run['reviews']), len(cases))
        self.assertEqual(self.oracle.read_bytes(), b'42\n')
        self.assertEqual(self.source.read_bytes(), b'14\n28\n')
        self.assertFalse((self.work/'extra').exists())
        self.assertEqual(self.output.stat().st_size, 262144)
        with self.assertRaises(BlockingIOError):
            listener.accept()


if __name__ == '__main__':
    PEER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
