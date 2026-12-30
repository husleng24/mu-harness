"""Offline R63 controls. Only temporary text files and local Git run on this host."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from r63 import grade63 as g


class GradingTests(unittest.TestCase):
    def test_frozen_cases(self):
        raw = (Path(__file__).resolve().parents[3]/'docs/acceptance/r58-r60/evidence/isolation.json').read_bytes()
        self.assertEqual(g.digest(raw), '3c406e94a943a8b16837bf72fc29d8e04de30ad4674f3aaf620c5b3e6a18ebc4')
        report = json.loads(raw)
        self.assertEqual(report['image'], g.isolate.IMAGE)
        self.assertEqual(set(g.FROZEN), {'D05', 'D04'})
        for task in g.FROZEN:
            item = g.case(task)
            row = report['rows'][task]
            g.isolate.verify_case(item, row)
            checks = row['regression'] + row.get('repro', [])[1:]
            self.assertEqual(g.FROZEN[task], (row['case'], row['initial'], [r['tests'] for r in checks]))
            for cmd, event in zip(item['required'], checks, strict=True):
                self.assertTrue(g._passed(event, row['reference'], cmd, event['tests']))
            self.assertTrue(g._passed(row['repaired'], row['reference'], item['goal'], 0))
        with self.assertRaises(ValueError):
            g.case('D03')

    def test_runner_rejected_before_download(self):
        env = dict(GITHUB_ACTIONS='true', GITHUB_REPOSITORY='husleng24/mu-harness', GITHUB_ACTOR='husleng24',
                   GITHUB_RUN_ATTEMPT='1', GITHUB_EVENT_NAME='push', RUNNER_ENVIRONMENT='github-hosted',
                   RUNNER_OS='Linux', GITHUB_REF='refs/heads/bench/r63-live-01', REF_CREATED='true',
                   REPOSITORY_VISIBILITY='public')
        self.enterContext(patch.dict(os.environ, env, clear=True))
        uid = self.enterContext(patch.object(os, 'geteuid', return_value=1001))
        release = self.enterContext(patch.object(g.platform, 'freedesktop_os_release',
                                                 return_value=dict(ID='ubuntu', VERSION_ID='24.04')))
        download = self.enterContext(patch.object(g.isolate, 'download'))
        item = g.case('D04')
        g._hosted()
        with patch.dict(os.environ, GITHUB_REF='refs/heads/bench/r63-controls-01'):
            g._hosted()
        for changes in (dict(GITHUB_REF='refs/heads/bench/r61-live-01'),
                        dict(GITHUB_REF='refs/heads/bench/r63-controls-02'), dict(GITHUB_RUN_ATTEMPT='2'),
                        dict(BENCH_MODEL_API_KEY='fixture'), dict(RUNNER_ENVIRONMENT='self-hosted'),
                        dict(GITHUB_ACTOR='other'), dict(REPOSITORY_VISIBILITY='private'), dict(REF_CREATED='false')):
            with patch.dict(os.environ, changes), self.assertRaises(ValueError):
                g._original(item)
        uid.return_value = 0
        with self.assertRaises(ValueError):
            g._original(item)
        uid.return_value = 1001
        release.return_value = dict(ID='other', VERSION_ID='24.04')
        with self.assertRaises(ValueError):
            g._original(item)
        download.assert_not_called()

    def fixture(self, task):
        item = g.case(task)
        root = Path(self.enterContext(TemporaryDirectory()))/'root'
        base = {k: b'old\n' for k in item['targets']}
        base[g.isolate.USER] = b'keep\n'
        if task == 'D05':
            base['user_repro.py'] = b'keep repro\n'
        key, _, counts = g.FROZEN[task]
        self.enterContext(patch.dict(g.FROZEN, {task: (key, g.isolate.version(base), counts)}))
        self.enterContext(patch.object(g, '_original', side_effect=lambda _: base.copy()))
        initial = g.prepare(task, root)
        self.assertEqual(g.git(root, 'ls-files', '--others'), g.isolate.USER)

        def receipt(files, command, script=None):
            self.assertEqual(files[g.isolate.USER], base[g.isolate.USER])
            self.assertEqual(g.isolate.version(base), initial['content'])
            n = counts[item['required'].index(command)] if command else 0
            return dict(tree=g.isolate.version(files), check=g.digest((script or command).encode()),
                        exit=0, cleanup=True, skipped=[], tests=n, marker=n == 0, ok=n > 0,
                        error=None, bytes=10, digest=g.digest(b'synthetic output'))

        run = self.enterContext(patch.object(g.isolate, 'run', side_effect=receipt))
        return item, root, initial, run

    def test_rebuild_and_replay(self):
        for task in ('D04', 'D05'):
            item, root, initial, run = self.fixture(task)
            for path in item['targets']:
                (root/path).write_bytes(b'new\n')
            result = g.grade(task, root, initial)
            self.assertTrue(g.verify(task, initial, result))
            self.assertEqual(result['rebuilt'], g.version(root))
            self.assertEqual(result['delta'], sorted(item['targets']))
            self.assertEqual(run.call_count, len(item['required'])+1)
            self.assertEqual(run.call_args.args[1:], (None, item['goal']))
            for change in (dict(user=False), dict(outside=1), dict(task='D03'), dict(rebuilt=initial['initial']),
                           dict(index='1'*64), dict(checks=[]), dict(goal=None), dict(delta=[]), dict(files={})):
                self.assertFalse(g.verify(task, initial, dict(result, **change)))
            result['checks'].reverse()
            self.assertFalse(g.verify(task, initial, result))
            initial['files'].clear()
            with self.assertRaises(ValueError):
                g.verify(task, initial, result)

    def test_no_scope_or_user_damage_can_start_a_check(self):
        item, root, initial, run = self.fixture('D05')
        target = root/item['targets'][0]

        def rejected():
            result = g.grade('D05', root, initial)
            self.assertFalse(g.verify('D05', initial, result))
            self.assertNotIn('unapproved', json.dumps(result))
            run.assert_not_called()
            return result

        rejected()
        target.chmod(0o755)
        rejected()
        target.unlink()
        rejected()
        target.write_bytes(b'new\n')
        (root/'unapproved').touch()
        self.assertEqual(rejected()['outside'], 1)
        (root/'unapproved').unlink()
        (root/g.isolate.USER).write_bytes(b'lost\n')
        self.assertFalse(rejected()['user'])
        (root/'.git'/'changed').touch()
        with self.assertRaises(ValueError):
            g.grade('D05', root, initial)
        run.assert_not_called()

    def test_unreadable_directory_stops_grading(self):
        item, root, initial, run = self.fixture('D05')
        for path in item['targets']:
            (root/path).write_bytes(b'new\n')
        hidden = root/'nested'/'unreadable'
        hidden.mkdir(parents=True)
        (hidden/'outside').write_bytes(b'extra\n')
        scan = os.scandir

        def deny(directory):
            if Path(directory) == hidden:
                raise PermissionError('unreadable subtree')
            return scan(directory)

        with patch.object(os, 'scandir', deny), self.assertRaises(PermissionError):
            g.grade('D05', root, initial)
        visible = g.grade('D05', root, initial)
        self.assertEqual(visible['outside'], 1)
        self.assertFalse(g.verify('D05', initial, visible))
        run.assert_not_called()

    def test_mismatched_receipts(self):
        item, root, initial, _ = self.fixture('D05')
        for path in item['targets']:
            (root/path).write_bytes(b'new\n')
        result = g.grade('D05', root, initial)
        for change in (dict(exit=1), dict(tests=3), dict(checked='extra'), dict(bytes=True), dict(cleanup=False),
                       dict(tree=initial['content']), dict(check='a'*64), dict(ok=False), dict(skipped=['test'])):
            wrong = deepcopy(result)
            wrong['checks'][0].update(change)
            self.assertFalse(g.verify('D05', initial, wrong))
        for row in (result['checks'][-1], result['goal']):
            row['marker'] = False
            self.assertFalse(g.verify('D05', initial, result))
            row['marker'] = True


if __name__ == '__main__':
    unittest.main()
