"""Hosted identity and closure checks, no GitHub requests."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import hosted


class Admission(unittest.TestCase):
    def setUp(self):
        self.repo = dict(private=False, full_name=hosted.REPO)
        self.sha, self.run = 'a'*40, '100'
        self.info = dict(id=100, event='push', actor=dict(login='husleng24'), head_branch=hosted.BRANCH,
                         head_sha=self.sha, repository=self.repo, head_repository=self.repo.copy(),
                         path=hosted.FLOW, run_attempt=1, status='completed', conclusion='success')

    def test_only_exact_job(self):
        hosted._validate(self.info, self.sha, self.run)
        for key, val in dict(id=12, event='pull_request', head_branch='main', head_sha='b'*40,
                             actor=dict(login='other'), repository=dict(self.repo, private=True),
                             head_repository=dict(full_name='other'), path='test', run_attempt=2).items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                hosted._validate(dict(self.info, **{key: val}), self.sha, self.run)

    def test_completion(self):
        proof = dict(run=self.run, exchanges=20)
        line = b'...Z R67 link '+hosted._encode(proof)+b'\n'
        with patch.object(hosted, 'api', return_value=self.info), patch.object(hosted, '_read', return_value=line) as log:
            hosted.confirm(self.run, self.sha, proof)
            for invalid in (b'', line+line, line.replace(b'20', b'21')):
                log.return_value = invalid
                with self.assertRaises(ValueError):
                    hosted.confirm(self.run, self.sha, proof)
            log.return_value = line
            self.info['conclusion'] = 'cancelled'
            with self.assertRaises(ValueError):
                hosted.confirm(self.run, self.sha, proof)

    def test_reject_redirected_artifact(self):
        records = dict(workflow_runs=[self.info])
        job = dict(self.info, status='in_progress')
        artifact = dict(name='r67-ready', size_in_bytes=500, expired=False)
        with tempfile.TemporaryDirectory() as tmp:
            for listing in [[dict(artifact, expired=True)], [artifact, artifact], [dict(artifact, name='other')]]:
                with patch.object(hosted, 'api', side_effect=[records, job, dict(artifacts=listing)]), \
                        patch.object(hosted.subprocess, 'run') as download, self.assertRaises(ValueError):
                    hosted.await_ready(Path(tmp), self.sha)
                download.assert_not_called()

    def test_clean_on_failed_dispatch(self):
        paths = []

        def capture(folder):
            paths.append(folder)
            (folder/'endpoint.key').touch()
            return '0'*64

        with patch.object(hosted.link, 'identity', side_effect=capture), patch.object(hosted.os, 'getuid', return_value=501):
            with self.assertRaises(RuntimeError):
                with hosted.connect(Path('.'), 1, unittest.mock.Mock(side_effect=RuntimeError)):
                    self.fail('no session expected')
        self.assertFalse(paths[0].exists())
