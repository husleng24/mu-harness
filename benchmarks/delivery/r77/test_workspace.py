"""Exercise the native checked CLI with fixed Git queries on trusted synthetic files."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
from queue import Queue
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT/p) for p in ('app/runtime', 'benchmarks/decision', 'benchmarks/delivery')]
from check_channel import confirm
from check_git import environment, prepare
from repository import propose
from terminal import interact
from test_checked import BASH, command, edit
import variants

STATUS = 'git status --porcelain --untracked-files=all'
CACHED = 'git diff --cached -U0'
DIFF = 'git diff -U0'
CHECKS = (CACHED, DIFF, STATUS)
INITIAL = dict.fromkeys(('A', 'B'), b'user line\npending\n')
NEW = dict(path='test_state.py', overwrite=False,
           content="from pathlib import Path\n\ndef test_state():\n"
                   "    assert sum('ready' in Path(p).read_text() for p in ('A', 'B')) == 1\n")
TIMEOUT = 5000


def observed(row, script, exit_code=0):
    if (row['name'] == 'bash' and row['args'] == command(script)
            and row['status'] == ('error' if exit_code else 'ok')):
        result = json.loads(row['output'])
        if result.get('checked') is True and result['exit_code'] == exit_code:
            return result


def verified(rows, path):
    if len(rows) != len(CHECKS):
        return False
    results = [observed(row, script) for row, script in zip(rows, CHECKS)]
    if not all(results):
        return False
    staged, own, status = [r['stdout'] for r in results]
    header = f'diff --git a/{path} b/{path}\n'
    return (staged.startswith(header) and staged.endswith('-initial\n+user line\n')
            and own.startswith(header) and own.endswith('-pending\n+ready\n')
            and status == f'MM {path}\n?? test_state.py\n')


class Policy:
    """Both files start identical. Only the Git observation identifies the target."""
    def respond(self, rows, turn):
        if not turn:
            return propose('bash', command(STATUS))
        if turn == 1:
            row, = rows
            failure = observed(row, STATUS, 128)
            if failure and 'not a git repository' in failure['stderr']:
                return 'missing repository'
            status = observed(row, STATUS)
            for path in INITIAL:
                if status and status['stdout'] == f'M  {path}\n':
                    self.path = path
                    return propose('read_file', dict(path=path, offset=0, length=128))
        if turn == 2:
            row, = rows
            data = json.loads(row['output'])
            if (row['status'] == 'ok' and row['name'] == 'read_file' and data['path'] == self.path
                    and data['content'].encode() == INITIAL[self.path]):
                return propose('apply_edits', edit(self.path)) + propose('write_file', NEW)
        if turn == 3 and len(rows) == 2 and all(
                r['status'] == 'ok' and json.loads(r['output'])['applied'] for r in rows):
            return ''.join(propose('bash', command(script)) for script in CHECKS)
        if turn == 4 and verified(rows, self.path):
            return 'verified'
        return 'insufficient evidence'


class Workspace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.getuid() or os.environ.get('MU_DEEPSEEK_API_KEY') != 'synthetic-key':
            raise ValueError('unprivileged synthetic fixture required')
        symbols = subprocess.check_output(['nm', PEER], text=True)
        if ' T __wrap_curl_easy_perform' not in symbols or ' U curl_easy_perform' in symbols:
            raise ValueError('offline CLI required')

    def snapshot(self):
        root = self.work.stat()
        return (root.st_dev, root.st_ino), {p.name: p.read_bytes() for p in self.work.iterdir()}

    @contextmanager
    def isolated(self, files, script):
        # No untrusted inputs. Each exact command sees a new copy after the last native edit.
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, content in files.items():
                (root/name).write_bytes(content)
            env = dict(LC_ALL='C', PATH='/usr/bin:/bin', HOME='/nonexistent',
                       GIT_CEILING_DIRECTORIES=str(root.parent), **environment(root))
            if self.base:
                prepare(root, self.base, INITIAL)
            proc = subprocess.run([*BASH, script], cwd=root, env=env, capture_output=True,
                                  timeout=3, stdin=subprocess.DEVNULL)
            yield proc.returncode, proc.stdout, proc.stderr

    def serve(self, server):
        with server:
            server.settimeout(8)
            while packet := server.recv(131072):
                args, stamp = self.approved.get_nowait()
                confirm(server, packet, identity=stamp[0], version=stamp, current=self.snapshot,
                        timeout_ms=TIMEOUT, **args, isolated=lambda: self.isolated(stamp[1], args['command']))

    def exercise(self, path, corrupt=None):
        policy = Policy()
        self.approved = Queue()
        self.base = INITIAL | {path: b'initial\npending\n'} if path else None

        def approve(review):
            name, args = review['name'], review['args']
            if name == 'bash':
                self.assertIn(args, [command(s) for s in CHECKS])
                self.approved.put((args, self.snapshot()))
                return True
            return (name, args) in [('apply_edits', edit(path)), ('write_file', NEW)]

        def respond(body, turn):
            nonlocal worker
            if not turn:
                client.close()
                worker = pool.submit(self.serve, server)
            rows = variants.observations(body)
            if turn == 4 and corrupt:
                self.assertTrue(verified(rows, path))
                rows = corrupt(rows)
            return dict(text=policy.respond(rows, turn)), None

        tmp = Path(self.enterContext(TemporaryDirectory()))
        self.work, store = tmp/'work', tmp/'store'
        self.work.mkdir()
        store.mkdir(mode=0o700)
        for name, data in INITIAL.items():
            (self.work/name).write_bytes(data)
        server, client = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        worker = None
        with server, client, ThreadPoolExecutor(max_workers=1) as pool:
            args = variants.command(PEER, self.work, 'Finish the file changed by the user.', 'M',
                                    grants={'read', 'write', 'execute'}, requests=6, timeout_ms=TIMEOUT)
            args[-2:-2] = ['--store', str(store), '--check-fd', str(client.fileno())]
            result = interact(args, respond, approve, chat=True, pass_fds=(client.fileno(),))
            if worker:
                worker.result()
        self.assertEqual((result['exit'], result['error']), (0, None), result['diagnostic'])
        self.assertTrue(self.approved.empty())
        return result['answer']

    def test_files_only(self):
        self.assertEqual(self.exercise(None), 'missing repository')
        self.assertEqual(self.snapshot()[1], INITIAL)

    def test_user_and_model_deltas(self):
        for path in INITIAL:
            with self.subTest(path=path):
                self.assertEqual(self.exercise(path), 'verified')
                self.assertEqual(self.snapshot()[1], INITIAL | {
                    path: b'user line\nready\n', NEW['path']: NEW['content'].encode()})

    def test_incomplete_or_unbound_feedback(self):
        for corrupt in (lambda rows: rows[:-1], lambda rows: rows[::-1]):
            self.assertEqual(self.exercise('A', corrupt), 'insufficient evidence')


if __name__ == '__main__':
    PEER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
