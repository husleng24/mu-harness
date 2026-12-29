"""Offline GitHub Actions receipt checks. No gh invocation or network access."""
import io
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hosted_receipt as h

RUN = '52000000001'
HEAD = '0a'*20


def encode(obj):
    return (h.v.canonical(obj)+'\n').encode()


def pem(data):
    return ssl.DER_cert_to_PEM_cert(data).encode('ascii')


class Hosted(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.folder/'endpoint.pem').write_bytes(pem(b'client'))
        self.ready = dict(run=RUN, host='unit-test.trycloudflare.com', certificate=pem(b'runner').decode())
        self.checked = dict(run=RUN, exchanges=3, tls='TLSv1.3', client_sha256=h.v.sha(b'client'),
                            server_sha256=h.v.sha(b'runner'), transcript_sha256='a'*64)
        self.run = dict(id=int(RUN), head_sha=HEAD, run_attempt=1, event='push', actor=dict(login='husleng24'),
                        head_branch='bench/r34-controls-01', path='.github/workflows/deep-swe.yml',
                        repository=dict(full_name='husleng24/mu-harness'), head_repository=dict(full_name='husleng24/mu-harness'))
        self.job = dict(id=14231, run_id=int(RUN), head_sha=HEAD, run_attempt=1,
                        name='public-controls', labels=['ubuntu-24.04'])
        self.steps = ['Set up job', 'Check disposable runner and prepare KVM',
                      'Prepare disposable test identity and fixed endpoint',
                      'Publish temporary address and public test certificate',
                      'Await one trial and the independent grader', 'Publish only receipt',
                      'Clear temporary test files', 'Complete job']
        self.objects = {}
        self.artifacts = []
        self.objects['runs/'+RUN] = self.run
        self.objects['runs/'+RUN+'/jobs'] = dict(total_count=1, jobs=[self.job])
        self.objects['runs/'+RUN+'/artifacts'] = dict(total_count=1, artifacts=self.artifacts)
        self.enterContext(patch.object(h, '_api', side_effect=self.read))
        self.stage(False)
        self.archive('ready', encode(self.ready))

    def read(self, path):
        value = self.objects[path]
        return value if type(value) is bytes else encode(value)

    def stage(self, done):
        ok = dict(status='completed', conclusion='success')
        wait = dict(status='in_progress', conclusion=None)
        for item in (self.run, self.job):
            item.update(ok if done else wait)
        self.job['steps'] = [dict(name=name, **(ok if done or i < 4 else wait if i == 4
                                              else dict(status='pending', conclusion=None)))
                             for i, name in enumerate(self.steps)]

    def archive(self, tag, raw, *, extra=False):
        target = 'ready.json' if tag == 'ready' else 'checked.json'
        index = 0 if tag == 'ready' else 1
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as data:
            data.writestr(target, raw)
            if extra:
                data.writestr('other', b'')
        payload = buf.getvalue()
        record = dict(id=61+index, name='r34-'+tag, size_in_bytes=len(payload), expired=False,
                      workflow_run=dict(id=int(RUN), head_sha=HEAD, head_branch=self.run['head_branch']),
                      digest='sha256:'+h.v.sha(payload))
        self.artifacts[index:index+1] = [record]
        self.objects['runs/'+RUN+'/artifacts']['total_count'] = len(self.artifacts)
        self.objects['artifacts/'+str(record['id'])+'/zip'] = payload
        return record

    def receive(self, tag='ready'):
        return h.receive(self.folder, RUN, HEAD, tag)

    def close(self):
        self.stage(True)
        self.archive('linked', encode(self.checked))
        (self.folder/'checked.json').write_bytes(encode(self.checked))

    def test_verifies_before_exposing_ready_and_matches_both_der_on_close(self):
        ready = self.receive()
        self.assertEqual((self.folder/'ready.json').read_bytes(), encode(self.ready))
        self.assertEqual(ready, self.receive())
        self.assertEqual(ready['job'], self.job['id'])
        self.assertEqual(ready['mode'], 'trial')
        self.assertEqual(ready['client_sha256'], h.v.sha(b'client'))
        self.assertEqual(ready['payload_sha256'], h.v.sha(encode(self.ready)))
        self.close()
        linked = self.receive('linked')
        self.assertEqual(linked, self.receive('linked'))
        self.assertEqual(linked['exchanges'], 3)
        self.assertTrue(linked['cleanup'])
        for report in (ready, linked):
            raw = (self.folder/('hosted-'+report['tag']+'.json')).read_bytes()
            self.assertNotIn(b'trycloudflare', raw)
            self.assertNotIn(b'BEGIN CERTIFICATE', raw)
            self.assertEqual(h.v.parse(raw), report)

    def test_only_the_two_preparation_saves_may_be_skipped_after_cache_hits(self):
        first = self.job['steps'][1]
        for name in ('Save verified public client inputs', 'Save verified public disk'):
            first.update(name=name, conclusion='skipped')
            self.assertEqual(h._job(RUN, HEAD, False)['mode'], 'trial')
        for label, status in [('Verify public inputs before use or storage', 'skipped'),
                              ('Save verified public disk', 'failure')]:
            first.update(name=label, conclusion=status)
            with self.assertRaises(ValueError):
                h._job(RUN, HEAD, False)

    def test_calibration_is_never_reported_as_a_trial(self):
        self.steps[4] = 'Await one calibration and the independent grader'
        self.stage(False)
        self.assertEqual(self.receive()['mode'], 'calibration')
        self.close()
        self.assertEqual(self.receive('linked')['mode'], 'calibration')

    def test_interrupted_legacy_download_and_rehearsal_are_identifiable(self):
        self.steps[4] = 'Await one rehearsal and the independent grader'
        (self.folder/'ready.json').write_bytes(encode(self.ready))
        self.close()
        self.assertEqual(self.receive('linked')['mode'], 'rehearsal')

    def test_wrong_actor_branch_run_head_or_job(self):
        for obj, field, wrong in [(self.run, 'actor', dict(login='other')), (self.run, 'id', 222),
                                  (self.run, 'head_branch', 'main'), (self.run, 'event', 'workflow_dispatch'),
                                  (self.run, 'head_sha', 'b'*40), (self.run, 'run_attempt', 2),
                                  (self.run, 'path', '.github/workflows/other.yml'), (self.job, 'run_id', 222),
                                  (self.job, 'head_sha', 'c'*40), (self.job, 'run_attempt', 2),
                                  (self.job, 'name', 'unknown'), (self.job, 'labels', ['self-hosted'])]:
            with self.subTest(field=field), patch.dict(obj, {field:wrong}), self.assertRaises(ValueError):
                self.receive()
        self.assertFalse((self.folder/'ready.json').exists())

    def test_read_only_retries_unavailable_public_metadata(self):
        original = self.read
        pending = encode(dict(self.run, status='queued'))
        sequence = [subprocess.CalledProcessError(1, 'gh'), pending]

        def request(path):
            if sequence:
                item = sequence.pop(0)
                if isinstance(item, Exception):
                    raise item
                return item
            return original(path)

        with patch.object(h, '_api', side_effect=request), patch.object(h.time, 'sleep') as sleep:
            self.receive()
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [6, 12])

    def test_missed_or_unrelated_wait_never_creates_a_ready_file(self):
        for change in (dict(name='other wait'), dict(status='completed', conclusion='success')):
            with patch.dict(self.job['steps'][4], change), self.assertRaises(ValueError):
                self.receive()
        self.assertFalse((self.folder/'ready.json').exists())

    def test_bad_zip_digest_size_member_or_run_id(self):
        a = self.artifacts[0]
        for field, value in [('digest', 'sha256:'+'a'*64), ('size_in_bytes', 8193), ('expired', True),
                             ('workflow_run', dict(id=0))]:
            with self.subTest(field=field), patch.dict(a, {field:value}), self.assertRaises(ValueError):
                self.receive()
        self.archive('ready', encode(self.ready), extra=True)
        with self.assertRaises(ValueError):
            self.receive()
        self.archive('ready', encode(self.ready)+b' '*4096)
        with self.assertRaises(ValueError):
            self.receive()
        self.assertFalse((self.folder/'ready.json').exists())

    def test_bad_ready_binding_or_existing_conflict(self):
        for wrong in [dict(run='111'), dict(certificate=pem(b'client').decode()),
                      dict(host='non-service.example'), dict(extra='unreviewed')]:
            self.archive('ready', encode(dict(self.ready, **wrong)))
            with self.assertRaises(ValueError):
                self.receive()
        self.archive('ready', encode(self.ready))
        path = self.folder/'ready.json'
        path.write_bytes(b'other')
        with self.assertRaises(ValueError):
            self.receive()
        self.assertEqual(path.read_bytes(), b'other')
        self.assertFalse((self.folder/'hosted-ready.json').exists())

    def test_closure_rejects_existing_key_or_failed_cleanup(self):
        self.receive()
        self.close()
        key = self.folder/'endpoint.key'
        key.touch()
        with self.assertRaises(ValueError):
            self.receive('linked')
        key.unlink()
        self.job['steps'][-2]['conclusion'] = 'skipped'
        with self.assertRaises(ValueError):
            self.receive('linked')
        self.assertFalse((self.folder/'hosted-linked.json').exists())

    def test_match_one_push_even_after_temporary_metadata_failure(self):
        listing = dict(total_count=1, workflow_runs=[self.run])
        with patch.object(h, '_api', side_effect=[subprocess.TimeoutExpired('gh', 25),
                          encode(dict(total_count=0, workflow_runs=[])), encode(listing)]) as read, \
                patch.object(h.time, 'sleep'):
            self.assertEqual(h.find_run(HEAD), RUN)
            self.assertEqual(read.call_count, 3)
            self.assertEqual(read.call_args.args, ('runs?event=push&head_sha='+HEAD+'&per_page=4',))

    def test_wrong_branch_attempt_or_duplicates_cannot_select_an_endpoint(self):
        for bad in ([dict(self.run, run_attempt=2)], [dict(self.run, head_branch='main')],
                    [self.run, self.run], [dict(self.run, head_sha='f'*40)]):
            listing = dict(total_count=len(bad), workflow_runs=bad)
            with patch.object(h, '_api', return_value=encode(listing)), self.assertRaises(ValueError):
                h.find_run(HEAD)

    def test_conflicting_peer_receipts_or_fake_matching_digests(self):
        self.receive()
        self.close()
        for changed in [dict(exchanges=0), dict(tls='TLSv1.2'), dict(client_sha256='0'*64),
                        dict(server_sha256='1'*64), dict(transcript_sha256='mismatch'), dict(extra=0)]:
            raw = encode(dict(self.checked, **changed))
            self.archive('linked', raw)
            (self.folder/'checked.json').write_bytes(raw)
            with self.assertRaises(ValueError):
                self.receive('linked')
        self.archive('linked', encode(self.checked))
        with self.assertRaises(ValueError):
            self.receive('linked')
        self.assertFalse((self.folder/'hosted-linked.json').exists())


class GitHubRead(unittest.TestCase):
    def test_fixed_repository_get_and_bounded_output(self):
        def gh(args, **kwargs):
            self.assertEqual(args, ['gh', 'api', '--hostname', 'github.com', '--method', 'GET',
                                    'repos/husleng24/mu-harness/actions/artifacts/61/zip'])
            self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
            self.assertEqual(kwargs['stderr'], subprocess.DEVNULL)
            self.assertTrue(set(kwargs['env']) <= {'HOME', 'PATH', 'GH_CONFIG_DIR'})
            self.assertTrue(kwargs['check'])
            kwargs['stdout'].write(body)

        with patch.object(subprocess, 'run', side_effect=gh):
            body = b'1'*8192
            self.assertEqual(h._api('artifacts/61/zip'), body)
            body += b'2'
            with self.assertRaises(ValueError):
                h._api('artifacts/61/zip')


if __name__ == '__main__':
    unittest.main()
