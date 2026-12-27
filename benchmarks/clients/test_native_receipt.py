"""Public D runner receipts from synthetic boot, command, collection and grading data."""
import base64
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import native_receipt as receipt
from test_native_result import RAW
from test_runner_workspace import projection

v = receipt.v


def encode(data):
    if type(data) is dict:
        data = v.canonical(data).encode()
    return base64.b64encode(data).decode()


class Receipt(unittest.TestCase):
    def setUp(self):
        self.project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.spec = projection(self)['D1']
        source = receipt.runner_commit.workspace.source(self.spec)[2]
        self.facts = dict(start_sha256=source['start_sha256'], image_sha256=source['expected_image_sha256'],
                          input_sha256=self.spec['disk']['disk_sha256'], verifier_sha256=source['verifier_sha256'],
                          prompt_sha256=source['prompt_sha256'])
        self.name, self.prompt = 'mu-a', 'test synthetic prompt\nμ'.encode()
        self.identity = self.spec['identity']
        self.disk = self.project/'input.disk'
        self.disk.write_bytes(b'x'*512)
        self.disk.chmod(0o400)
        self.enterContext(patch.object(receipt.runner_client, 'HERE', self.project))
        sources = {k: dict(commit=s*40, digest=s*64, count=229) for k, s in [('mu-a', 'a'), ('mu-b', 'b')]}
        (self.project/'sources.json').write_text(v.canonical(sources))
        self.boot = [f"SOURCE {k} {s['commit']} {s['count']} {s['digest']}" for k, s in sources.items()]
        self.boot += ['ENTRY '+name+' '+v.object_digest(name) for name in
                      ('clients/bin/node', 'clients/codex/bin/codex', 'clients/pi/dist/bundle/cli.js')]
        self.boot += ['FILES 1764 '+'1'*64, 'INITRD '+'2'*64, 'STUDY_PLATFORM 2 8192 none 1798346300000', 'HOST_GUEST x86_64 kvm',
                      'Linux (none) example #1 SMP x86_64 GNU/Linux', '1: lo: <UP>', 'BUILD mu-a '+'3'*64,
                      'BUILD mu-b '+'4'*64, 'JOINT_DISKS=verified', 'DISK=/dev/vda RO=1 SECTORS=1',
                      'WORKSPACE=ext4 BLOCK_SIZE=4096 AVAILABLE=5242880',
                      f"NATIVE_READY mu-a {v.sha(self.prompt)} {'a'*40} {'b'*40} {'3'*64} 70 393216"]
        self.end = dict(returncode=0, counts=[2, 1, 0], stderr=encode(RAW),
                        changes={'2': dict(before_sha256='5'*64, after_sha256='6'*64)},
                        commands={'2': dict(mode='git', status=0, bytes=20)})
        self.bundle = b'raw bundle bytes' * 5000
        self.record = dict(status='collected', base='a'*40, tip='c'*40, tree='d'*40,
                           patch_sha256='e'*64, bundle_sha256=v.sha(self.bundle))
        self.tail = ['NATIVE_DETACHED=1', 'WORK_JOB_EXIT=0', 'WORKSPACE_UNMOUNTED=1',
                     'memory.peak', '123456', 'pids.peak', '9', 'cpu.stat', 'usage_usec 250',
                     'user_usec 150', 'system_usec 100', 'cgroup.events', 'populated 0', 'frozen 0',
                     'GUEST_EXIT=0', 'HOST_ELAPSED_MS 300001']
        self.callback = Mock()
        self.evaluate = self.enterContext(patch.object(receipt.runner_commit, 'evaluate',
                                                       side_effect=self.independent))

    def independent(self, project, spec, delivery, raw):
        self.callback.assert_called_once_with()
        self.assertEqual((project, spec), (self.project, self.spec))
        self.assertFalse((project/'collection').exists())
        if self.record['status'] == 'collected':
            self.assertEqual(raw, self.bundle)
            self.assertEqual(dict(delivery, status='collected'), self.record)
        else:
            self.assertEqual((delivery, raw), (None, None))
        return dict(task=spec.get('slot', 'D1'), input_sha256=self.facts['input_sha256'], verifier_sha256=self.facts['verifier_sha256'],
                    delivery='none' if delivery is None else 'commit', log_sha256='8'*64)

    def transcript(self):
        lines = self.boot + ['NATIVE_END '+encode(self.end), 'NATIVE_COLLECTION '+encode(self.record)]
        for index in range(0, len(self.bundle), 49152):
            lines.append(f'NATIVE_PART {index//49152} '+encode(self.bundle[index:index+49152]))
        return ('\r\n'.join(lines+self.tail)+'\n').encode()

    def launch(self, prefix=None):
        raw = ('\r\n'.join(self.boot)+'\r\n').encode() if prefix is None else prefix
        return receipt.launch(raw, self.spec, self.name, self.facts, self.prompt)

    def review(self, raw=None):
        return v.parse(receipt.review(raw or self.transcript(), self.project, self.spec, self.name, self.facts,
                                     self.prompt, self.callback))

    def refuses(self, raw=None):
        with self.assertRaises(ValueError):
            self.review(raw)
        self.callback.assert_not_called()
        self.evaluate.assert_not_called()

    def pi(self):
        self.name = 'pi'
        binary = v.object_digest('clients/pi/dist/bundle/cli.js')
        self.boot[-1] = f"NATIVE_READY pi {v.sha(self.prompt)} {'a'*40} {'b'*40} {binary} 70 393216 {'5'*64}"
        self.end = dict(returncode=0, counts=[2, 1, 0], blocked=False, unobserved=0,
                        actions=[[1, '6'*64, 'bash', 'git', ['exec'], False, '7'*64, '8'*64, '9'*64,
                                  0, 40, 'a'*64]])

    def test_pi_launch_and_real_git_command_required(self):
        self.pi()
        boot = v.parse(self.launch())
        self.assertEqual(boot['config_sha256'], '5'*64)
        self.assertEqual(boot['binary_sha256'], boot['entries']['clients/pi/dist/bundle/cli.js'])
        for broken in (self.boot[-1][:-1], self.boot[-1].replace(boot['binary_sha256'], '3'*64)):
            with patch.object(self, 'boot', self.boot[:-1]+[broken]):
                self.refuses()
        with patch.dict(self.end, actions=[self.end['actions'][0][:3]+['execute']+self.end['actions'][0][4:]]):
            self.refuses()
        self.assertEqual(self.review()['end'], self.end)

    def test_codex_sequence_is_execution_order_within_turn(self):
        self.name = 'codex'
        binary = v.object_digest('clients/codex/bin/codex')
        self.boot[-1] = f"NATIVE_READY codex {v.sha(self.prompt)} {'a'*40} {'b'*40} {binary} 70 393216 {'5'*64}"
        self.end = dict(returncode=0, counts=[2, 2, 1], blocked=False, unobserved=0,
                        actions=[[1, '6'*64, 'Bash', 'git', 2, '7'*64, '8'*64, '9'*64, 0, 40, 'a'*64],
                                 [1, 'a'*64, 'Bash', 'execute', 1, 'c'*64, 'd'*64, '8'*64, 2, 16, 'b'*64],
                                 [1, 'e'*64, 'apply_patch', 'deny', None, None, None, None, None, None, None]])
        for row, field, value in [(0, 4, 1), (1, 0, 2), (2, 5, '9'*64), (0, 4, 3), (0, 6, 'e'*64),
                                  (0, 5, 'c'*64), (1, 8, -1), (1, 3, 'write'), (0, 2, 'apply_patch')]:
            actions = [item.copy() for item in self.end['actions']]
            actions[row][field] = value
            with patch.dict(self.end, actions=actions):
                self.refuses()
        self.assertEqual(self.review()['end'], self.end)

    def test_pi_terminal_does_not_upgrade_missing_effects(self):
        self.pi()
        for key, value in [('counts', [2, 0, 1]), ('blocked', True), ('unobserved', 1),
                           ('returncode', True), ('commands', {}), ('actions', [])]:
            with patch.dict(self.end, {key: value}):
                self.refuses()
        for index, value in [(0, 2), (1, 'x'), (2, 'edit'), (3, 'deny'), (4, []), (5, None),
                             (6, ''), (7, None), (8, None), (9, True), (10, 131073), (11, None)]:
            fields = self.end['actions'][0].copy()
            fields[index] = value
            with patch.dict(self.end, actions=[fields]):
                self.refuses()

    def test_launch_measures_prompt_independently_of_approved_task(self):
        raw = self.launch()
        self.assertLessEqual(len(raw), 65536)
        launch = v.parse(raw)
        self.assertEqual(launch['facts'], self.facts)
        self.assertEqual([launch[k] for k in ('cpu', 'memory_bytes', 'network', 'boot_ms')],
                         [2, 8192*2**20, 'no-network', 1798346300000])
        self.assertEqual(launch['prompt'].encode(), self.prompt)
        self.assertEqual(launch['task_sha256'], v.sha(self.prompt))
        self.assertNotEqual(launch['task_sha256'], launch['facts']['prompt_sha256'])
        self.assertEqual(launch['builds'][self.name], launch['binary_sha256'])
        for key in list(self.facts):
            with self.subTest(key=key), patch.dict(self.facts, {key: 'f'*64}), self.assertRaises(ValueError):
                self.launch()

    def test_bad_start_is_rejected_before_release_and_again_after_eof(self):
        for before, after in [('mu-a '+v.sha(self.prompt), 'mu-b '+v.sha(self.prompt)),
                              (v.sha(self.prompt), 'f'*64), ('BUILD mu-a '+'3'*64, 'BUILD mu-a '+'0'*64),
                              ('STUDY_PLATFORM 2', 'STUDY_PLATFORM 1'), ('8192', '4096'), ('none 1798', 'user 1798'),
                              ('kvm', 'tcg'), ('1764', '1765'), ('70 393216', '70 4096'), ('70 393216', '71 393216'),
                              ('RO=1', 'RO=0'), ('SECTORS=1', 'SECTORS=2'), ('5242880', '5242879'),
                              ('SOURCE mu-b', 'SOURCE mu-a'), ('INITRD ', 'INITRD 0'),
                              ('NATIVE_READY', 'NATIVE_READY\nNATIVE_READY'),
                              ('JOINT_DISKS', 'DIAGNOSTIC private\nJOINT_DISKS')]:
            with self.subTest(before=before):
                raw = self.transcript().replace(before.encode(), after.encode())
                with self.assertRaises(ValueError):
                    self.launch(raw.split(b'NATIVE_END')[0])
                self.refuses(raw)

    def test_second_client_has_its_own_binary(self):
        self.name = 'mu-b'
        self.boot[-1] = self.boot[-1].replace('mu-a', 'mu-b')
        self.refuses()
        self.boot[-1] = self.boot[-1].replace('3'*64, '4'*64)
        result = self.review()
        self.assertEqual(result['launch_sha256'], v.sha(self.launch()))
        self.assertEqual(v.parse(self.launch())['binary_sha256'], '4'*64)

    def test_host_setup_must_precede_boot_and_build_must_precede_mount(self):
        for start, after in [('INITRD ', 'HOST_GUEST '), ('BUILD mu-b ', 'JOINT_DISKS=')]:
            before = self.boot[:]
            i, j = [next(idx for idx, line in enumerate(before) if line.startswith(s)) for s in (start, after)]
            self.boot[i], self.boot[j] = self.boot[j], self.boot[i]
            self.refuses()
            self.boot = before

    def test_full_review_grades_after_teardown_and_does_not_disclose_the_bundle(self):
        raw = self.transcript()
        with self.assertRaises(ValueError):
            receipt.runner_client.guest_report(raw.decode().splitlines())
        result = self.review(raw)
        self.assertEqual(result['end'], self.end)
        self.assertEqual(result['collection'], self.record)
        self.assertEqual(result['launch_sha256'], v.sha(self.launch()))
        self.assertEqual(result['independent']['delivery'], 'commit')
        self.assertEqual(result['guest']['host_elapsed_ms'], 300001)
        self.assertNotIn('synthetic', result['guest'])
        self.assertNotIn(encode(self.bundle[:120]), v.canonical(result))
        self.assertNotIn('NATIVE_', v.canonical(result))
        self.assertNotIn('test synthetic prompt', v.canonical(result))
        self.evaluate.assert_called_once()

    def empty(self, mode):
        self.bundle = b''
        self.record.update(status=mode, patch_sha256='', bundle_sha256='')
        if mode == 'no_commit':
            self.record['tip'] = self.identity['head']
        if mode in ('no_commit', 'empty_commit'):
            self.record['tree'] = self.identity['tree']

    def test_only_the_released_prompt_can_reach_the_private_grader(self):
        import runner_holdout
        self.facts['prompt_sha256'] = v.sha(self.prompt)
        self.spec = dict(self.facts, slot='V2', id='invented-private-task', f2p_total=1, p2p_total=2,
                         checksum='7'*64, image=runner_holdout.grader.images.REGISTRY+':example',
                         identity=self.identity, disk=self.spec['disk'])
        with patch.object(runner_holdout, 'evaluate', side_effect=self.independent) as private:
            with patch.dict(self.spec, prompt_sha256='1'*64), patch.dict(self.facts, prompt_sha256='1'*64):
                with self.assertRaises(ValueError):
                    self.launch()
            launch = v.parse(self.launch())
            self.assertEqual(launch['task'], 'V2')
            self.assertEqual(launch['facts'], self.facts)
            self.assertNotIn(self.spec['id'], v.canonical(launch))
            with patch.object(self, 'tail', self.tail[1:]), self.assertRaises(ValueError):
                self.review()
            private.assert_not_called()
            self.assertEqual(self.review()['independent']['delivery'], 'commit')
            private.assert_called_once()
            private.side_effect = None
            private.return_value = dict(task='T1')
            with self.assertRaisesRegex(ValueError, 'unrelated independent grade'):
                self.review()
            self.evaluate.assert_not_called()

    def test_confirmed_non_delivery_is_explicit(self):
        for mode in ('empty_commit', 'no_commit', 'non_ancestor', 'bundle_capacity'):
            with self.subTest(mode=mode), patch.dict(self.record):
                self.empty(mode)
                result = self.review()
                self.assertEqual(result['independent']['delivery'], 'none')
                self.assertEqual(result['collection']['status'], mode)
                self.evaluate.assert_called_once()
                self.evaluate.reset_mock()
                self.callback.reset_mock()

    def test_missing_or_damaged_collection_cannot_be_a_non_delivery(self):
        for mode in ('execution_failed', 'unknown', 'collected', 'no_commit', 'empty_commit'):
            with self.subTest(mode=mode), patch.dict(self.record):
                self.empty(mode)
                self.record['tree'] = 'c'*40
                self.refuses()

    def test_duplicate_reordered_or_unconfirmed_events_never_trigger_the_grader(self):
        lines = self.transcript().splitlines(keepends=True)
        for i, line in enumerate(lines):
            if line.startswith((b'NATIVE_', b'WORK_JOB', b'WORKSPACE', b'populated', b'GUEST_EXIT')):
                with self.subTest(tag=line[:20]):
                    self.refuses(b''.join(lines[:i]+lines[i+1:]))
                    self.refuses(b''.join(lines[:i]+[line]+lines[i:]))
        for before, after in [(b'PART 1 ', b'PART 0 '), (b'PART 0 ', b'PART 0 ='), (b'populated 0', b'populated 1'),
                              (b'300001', b'11400000'), (b'WORK_JOB_EXIT=0', b'WORK_JOB_EXIT=1'),
                              (b'NATIVE_COLLECTION', b'EXCHANGE leaked\nNATIVE_COLLECTION')]:
            self.refuses(self.transcript().replace(before, after))
        self.refuses(self.transcript()+b'SOURCE excess\n')
        self.refuses(self.transcript()[:-1])
        self.disk.chmod(0o600)
        self.refuses()

    def test_malformed_client_facts_and_unauthorized_commit_are_rejected(self):
        for bad in (dict(counts=[True,1,0]), dict(counts=[3,1,0]), dict(returncode=3), dict(changes={}),
                    dict(stderr=encode(RAW.replace(b'closed=1', b'closed=0'))),
                    dict(stderr=encode(RAW+b'excess\n')), dict(commands={}), dict(raw='private')):
            with self.subTest(field=list(bad)), patch.dict(self.end, bad):
                self.refuses()
        for bad in (dict(mode='execute'), dict(status=True), dict(bytes=131073)):
            with patch.dict(self.end['commands']['2'], bad):
                self.refuses()
        self.record['bundle_sha256'] = '0'*64
        self.refuses()

    def test_lost_connection_or_grader_failure_never_retries(self):
        self.callback.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.review()
        self.evaluate.assert_not_called()
        self.callback.side_effect = None
        self.callback.reset_mock()
        self.evaluate.side_effect = RuntimeError()
        with self.assertRaises(RuntimeError):
            self.review()
        self.evaluate.assert_called_once()


if __name__ == '__main__':
    unittest.main()
