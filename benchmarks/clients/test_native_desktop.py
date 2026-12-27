"""The public task, pinned images and actual build all precede even synthetic responses."""
import base64
from unittest.mock import Mock
import unittest

import native_desktop as desktop
from native_desktop import v


class Desktop(unittest.TestCase):
    def setUp(self):
        identity = dict(head='a'*40, tree='b'*40, disk_sha256='c'*64)
        self.prior = dict(installed_files=1764, installed_sha256='d'*64, entries={'tool':'e'*64},
                          sources={'mu-a': dict(commit='f'*40)}, builds={'mu-a':'1'*64})
        program = dict(arch='x86_64', commit='f'*40, binary_sha256='1'*64)
        self.task = dict(start_sha256='2'*64, prompt_sha256=v.sha(b'public'), input_sha256='c'*64,
                         image_sha256='4'*64, verifier_sha256='5'*64)
        self.manifest = dict(tasks=dict(D1=self.task), versions=dict(A=program))
        self.identity = identity
        self.data = dict(self.prior, name='mu-a', task='D1', facts=self.task, arch='x86_64', accelerator='kvm',
                         max_requests=70, max_tokens=393216, binary_sha256='1'*64, head='a'*40, tree='b'*40,
                         prompt='public', task_sha256=v.sha(b'public'), initrd_sha256='6'*64)

    def test_launch_before_first_turn(self):
        def verify(**extra):
            return desktop.verify_launch(v.canonical(dict(self.data, **extra)).encode(), 'D1', 'A',
                                         self.manifest, self.prior, self.identity)
        self.assertEqual(verify(), self.data)
        for key, value in self.data.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(**{key: 'changed'})

    def test_negative_grade_only_after_confirmed_delivery(self):
        rehearsal = Mock(tip='5'*40, counts=(6, 5, 0))
        rehearsal.finish.return_value = dict(synthetic=True)
        record = dict(base='a'*40, tip=rehearsal.tip, tree='d'*40, bundle_sha256='7'*64, patch_sha256='8'*64)
        grade = dict(record, delivery='commit', task='D1', ancestor=True, accelerator='kvm', guest_exit=0,
                     input_sha256=self.task['input_sha256'], verifier_sha256=self.task['verifier_sha256'],
                     rewards=dict(reward=0, f2p_total=108, f2p_passed=0, p2p_total=1404, p2p_passed=1404))
        commands = {'8':dict(mode='execute', status=0, bytes=20), '10':dict(mode='git', status=0, bytes=41)}
        end = dict(commands=commands, counts=list(rehearsal.counts), stderr=base64.b64encode(b'checked').decode(),
                   returncode=0, changes={})
        checked = dict(end=end, log_sha256='3'*64, guest=dict(guest_exit=0, final_populated=0), unmounted=True,
                       collection=dict(record, status='collected'), independent=grade,
                       launch_sha256=v.object_digest(self.data))

        def verify(**extra):
            return desktop.confirm(rehearsal, self.data, v.canonical(dict(checked, **extra)).encode())

        result = verify()
        self.assertTrue(result['synthetic'])
        self.assertNotIn('prompt', result['launch'])
        self.assertEqual(result['model_requests'], 0)
        for wrong in [dict(unmounted=False), dict(launch_sha256='8'*64),
                      dict(independent=dict(grade, ancestor=False)), dict(independent=dict(grade, tip='0'*40)),
                      dict(independent=dict(grade, rewards=dict(grade['rewards'], reward=1))),
                      dict(collection=dict(checked['collection'], tree=self.data['tree']))]:
            with self.assertRaises(ValueError):
                verify(**wrong)
        rehearsal.finish.assert_called_once()


if __name__ == '__main__':
    unittest.main()
