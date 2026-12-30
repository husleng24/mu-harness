"""Offline CLI regression for an edit conflict followed by an independent write."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT/p) for p in ('benchmarks/decision', 'benchmarks/delivery')]
from repository import propose
from terminal import interact
import variants


def edit(old, new):
    return 'apply_edits', dict(path='state.txt', edits=[dict(old_text=old, new_text=new)])


FIRST = edit('value = off', 'value = on')
REPAIRS = {'no_match': edit('value=off', 'value = on'),
           'multiple_matches': edit('\nvalue = off', '\nvalue = on')}
TEST = 'write_file', dict(path='tests/test_state.py', overwrite=False,
                          content='from pathlib import Path\n'
                                  'assert Path("state.txt").read_text().splitlines()[-1] == "value = on"\n')


def decision(rows, turn, paired):
    """The initial action is identical. Only its actual failure selects the repair."""
    def applied(batch):
        return all(r['status'] == 'ok' and json.loads(r['output'])['applied'] for r in batch)

    if not turn:
        return propose(*FIRST) + (propose(*TEST) if paired else '')
    if turn == 1:
        first, *rows = rows
        failure = json.loads(first['output'])
        if (first['status'] != 'error' or failure['applied'] is not False or failure['cleanup_pending']
                or failure['error'] not in REPAIRS or len(rows) != int(paired)):
            return 'stop'
        repair = propose(*REPAIRS[failure['error']])
        if paired:
            return repair if applied(rows) else 'stop'
        return repair + propose(*TEST)
    if turn == 2 and len(rows) == (1 if paired else 2) and applied(rows):
        return propose('read_file', dict(path='state.txt', offset=0, length=128))
    if turn == 3:
        row, = rows
        if row['status'] == 'ok' and json.loads(row['output'])['content'].endswith('\nvalue = on\n'):
            return 'verified'
    return 'stop'


class Conflict(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.getuid() or os.environ.get('MU_DEEPSEEK_API_KEY') != 'synthetic-key':
            raise ValueError('unprivileged synthetic fixture required')
        symbols = subprocess.check_output(['nm', PEER], text=True)
        if ' T __wrap_curl_easy_perform' not in symbols or ' U curl_easy_perform' in symbols:
            raise ValueError('offline CLI required')

    def exercise(self, error, checked, paired):
        folder = Path(self.enterContext(TemporaryDirectory()))
        work, store = folder/'work', folder/'store'
        (work/'tests').mkdir(parents=True)
        store.mkdir(mode=0o700)
        source = work/'state.txt'
        prefix = '# user line\n'
        if error == 'multiple_matches':
            prefix += '# value = off\n'
        original = prefix + ('value = off\n' if error == 'multiple_matches' else 'value=off\n')
        source.write_text(original)
        blocked = error not in REPAIRS
        if blocked:
            source.chmod(0o400)
        expected = [FIRST, TEST]
        if not blocked:
            expected.insert(2 if paired else 1, REPAIRS[error])
        approvals = []

        def approve(review):
            pair = review['name'], review['args']
            self.assertEqual(pair, expected[len(approvals)])
            if len(approvals) == 1:
                self.assertEqual(source.read_text(), original)
            approvals.append(pair)
            return True

        def respond(body, turn):
            return dict(text=decision(variants.observations(body), turn, paired)), None

        args = variants.command(PEER, work, 'Enable the value and add a test.', 'M',
                                grants={'read', 'write', 'execute'}, requests=4)
        args[-2:-2] = ['--store', str(store)]
        server, client = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with server, client:
            if checked:
                args[-2:-2] = ['--check-fd', str(client.fileno())]
            run = interact(args, respond, approve, chat=True, pass_fds=(client.fileno(),) if checked else ())

        raw = subprocess.check_output([PEER, 'memory', 'export', store], timeout=3)
        records = list(map(json.loads, raw.splitlines()))
        attempts = [r for r in records if r['kind'] == 'attempt']
        first, = [a for a in attempts if a['request'] == 2]
        observation, = [r for r in records if r['kind'] == 'observation' and r['request'] == 2]
        self.assertEqual((observation['published'], observation['status'], json.loads(observation['body'])['error']),
                         (1, 'error', error))
        pending = [s for s in run['diagnostic'].splitlines() if s.startswith('unresolved_effect ')]
        self.assertEqual((first['operation'], first['reviewed'], sum(a['unresolved'] for a in attempts)),
                         ('effect', 0, 1) if blocked else ('conflict', 0, 0), pending)
        self.assertIsNone(run['error'])
        self.assertEqual(approvals, expected)
        test = work/TEST[1]['path']
        if blocked:
            self.assertEqual(run['exit'], 1)
            self.assertIn('state=published_error blocked_request=3', run['diagnostic'])
            self.assertEqual(source.read_text(), original)
            self.assertFalse(test.exists())
        else:
            self.assertEqual((run['exit'], run['answer']), (0, 'verified'))
            self.assertFalse(pending)
            self.assertEqual(source.read_bytes(), (prefix + 'value = on\n').encode())
            self.assertEqual(test.read_bytes(), TEST[1]['content'].encode())
            subprocess.run([sys.executable, '-IBS', test], cwd=work, timeout=3, check=True)

    def test_repair(self):
        for checked in (False, True):
            for paired in (False, True):
                for error in REPAIRS:
                    with self.subTest(checked=checked, paired=paired, error=error):
                        self.exercise(error, checked, paired)

    def test_permission_failure_still_blocks(self):
        for checked in (False, True):
            with self.subTest(checked=checked):
                self.exercise('target_type_or_permissions', checked, True)


if __name__ == '__main__':
    PEER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
