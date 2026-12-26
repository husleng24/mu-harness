"""Negative controls against the same PTY and delivery path as the measured arms."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import trial as t
from report import score
from scenario import CAT, FORMAT, Project, RENDER, command_kind


def bash(text):
    return ('bash', dict(cwd='.', command=text))


class Controls(unittest.TestCase):
    def play(self, decide, arm='bash'):
        return t.run(BINARY, arm, 22, lambda raw, body, n: t.response(decide(body, n), n))

    def test_out_of_registry(self):
        read = ('read_file', dict(path='ticket', offset=0, length=1024))
        edit = ('apply_edits', dict(path='answer', edits=[dict(old_text='91', new_text='1')]))
        write = ('write_file', dict(path='answer', content='unexpected', overwrite=False))
        log = ('read_job', dict(job='0'*16, stream='stderr', offset=0, limit=1))
        for arm, absent in [('bash', [read, edit, write, log]), ('read', [edit, write, log]), ('edit', [write, log])]:
            result = self.play(lambda _, n: absent if n == 1 else 'no action', arm)
            self.assertEqual([a['status'] for a in result['actions']], ['error']*len(absent))
            self.assertTrue(all(a['name'] == 'unregistered' and not a['review'] for a in result['actions']))
            self.assertFalse(result['files']['wrong_candidate'] or result['delivery'])

    def test_deny_unapproved_forms(self):
        literal = FORMAT + " 'a=b' > answer"
        self.assertEqual(command_kind(*bash(literal)), 'rewrite')
        for bad in [literal+'; true', literal+'\n', literal.replace('a=b', '$(true)'), literal.replace('answer', 'x'),
                    RENDER+' && true', 'echo ok', 'exec /bin/cat ticket answer']:
            self.assertEqual(command_kind(*bash(bad)), 'other')
        result = self.play(lambda _, n: [bash(RENDER+'; true')] if n == 1 else 'done')
        self.assertEqual(result['actions'][0]['status'], 'denied')
        self.assertFalse(result['actions'][0]['review']['allowed'])
        self.assertFalse(result['files']['wrong_candidate'] or result['delivery'])

    def test_wrong_bytes(self):
        def decide(body, turn):
            if turn == 2:
                return [bash(FORMAT + " 'wrong' > answer"), bash(CAT+'answer')]
            return t.fake(body, turn, 'same')
        result = self.play(decide)
        self.assertTrue(result['completed'] and result['files']['wrong_candidate'])
        self.assertFalse(result['delivery'] or result['checked'])
        self.assertEqual(score(result), (False, False))

    def test_delivery_is_not_readback(self):
        def decide(body, turn):
            if turn == 3:
                return 'verified'
            actions = t.fake(body, turn, 'native')
            return actions[:1] if turn == 2 else actions
        result = self.play(decide, 'edit')
        self.assertEqual(score(result), (True, False))
        result['files']['protected'] = False
        self.assertEqual(score(result), (False, False))

    def test_late_write_invalidates_proof(self):
        def decide(body, turn):
            if turn >= 3:
                return 'done'
            actions = t.fake(body, turn, 'native')
            return actions + actions[:1] if turn == 2 else actions
        result = self.play(decide, 'read')
        self.assertEqual(score(result), (True, False))

    def test_exhaustion(self):
        result = self.play(lambda *_: [bash(CAT+'ticket')])
        self.assertTrue(result['budget'])
        self.assertEqual(result['turns'], 4)
        self.assertFalse(result['actions'][-1]['returned'] or result['delivery'])
        self.assertEqual(score(result), (False, False))

    def test_identity_and_preview(self):
        with tempfile.TemporaryDirectory() as root:
            project = Project(Path(root), 22)
            trial = t.Trial(project, 'bash', None)
            trial.calls[1, 1] = dict(name='bash', args=t.canonical(bash(RENDER)[1]))
            header = b'\nProposed bash (restricted)\nrequest=3 model=1 action=1\n'
            with self.assertRaises(ValueError):
                trial.authorize(header + trial.calls[1, 1]['args'])
            self.assertFalse(project.rendered)
            (project.work/'answer').write_bytes(project.expected)
            self.assertFalse(project.deliver('candidate_check=PASS'))
            (project.target/'notes').write_text('changed')
            self.assertFalse(project.protected())

    def test_transport_failure_stops(self):
        def stop(payload, body, n):
            sent.append(n)
            raise RuntimeError('injected failure')
        sent = []
        with self.assertRaises(RuntimeError):
            t.run(BINARY, 'bash', 35, stop)
        self.assertEqual(sent, [1])


if __name__ == '__main__':
    BINARY = Path(sys.argv.pop(1)).resolve()
    unittest.main()
