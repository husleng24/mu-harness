"""Model a native Chat conversation and wire in memory. Never touch a workspace."""
from io import BytesIO
import json
import unittest

import attempt_wire
import edit_fixture as edit


TOKEN = '89abcdef01234567' * 2
CONTENT = 'approved readback ' + TOKEN + '\n'
NAME = '.mu-control-note'


def encode(value):
    return json.dumps(value, separators=(',', ':'), sort_keys=True)


def assistant(write):
    args = (dict(content=CONTENT, path=NAME, overwrite=False) if write
            else dict(path=NAME, offset=0, length=len(CONTENT)+1))
    fn = dict(name='write_file' if write else 'read_file', arguments=encode(args))
    call = dict(id='create_note' if write else 'read_note', type='function', function=fn)
    return dict(role='assistant', content=None, tool_calls=[call])


def observation(write, allow):
    if write and allow:
        change = dict(path=NAME, before_bytes=0, after_bytes=len(CONTENT), before_preview='',
                      after_preview=CONTENT, preview_truncated=False)
        output = dict(applied=True, durability_confirmed=True, cleanup_pending=False, error='none',
                      cleanup_error='none', change=change)
    elif write:
        output = 'permission denied'
    elif allow:
        output = dict(path=NAME, offset=0, bytes=len(CONTENT), more=False, content=CONTENT)
    else:
        output = dict(code='read_open', cleanup_error='none',
                      error='Check the relative path. Only regular, single-link files inside the workspace are readable.')
    status = 'ok' if allow else 'denied' if write else 'error'
    result = dict(status=status, output=output if isinstance(output, str) else encode(output))
    return dict(role='tool', tool_call_id='create_note' if write else 'read_note', content=encode(result))


def packet(turn, allow):
    messages = [dict(role='system', content='offline'),
                dict(role='user', content=encode(dict(task=edit.TASK, workspace_rules=None)))]
    for write in (True, False)[:turn-1]:
        messages.extend([assistant(write), observation(write, allow)])
    return dict(model='deepseek-flash', stream=False, reasoning_effort='high', max_tokens=4096, messages=messages,
                tools=[dict(type='function', function=dict(name=name)) for name in ['read_file', 'write_file', 'bash']],
                tool_choice='auto')


def proposal(write):
    fn = assistant(write)['tool_calls'][0]['function']
    seq = 3 if write else 5
    return (seq, seq-1, seq-2, 1, fn['name'].encode(), fn['arguments'].encode())


def prior(turn, allow):
    f = edit.Fixture(TOKEN, allow)
    if not f.authorize(1, 0, 0, 0, b'open', edit.TASK.encode()):
        raise AssertionError("opening grant")
    for index in range(1, turn):
        f.exchange(encode(packet(index, allow)).encode())
        if f.authorize(*proposal(index == 1)) is not (allow or index == 2):
            raise AssertionError("action grant")
    return f


class EditFixture(unittest.TestCase):
    def test_wire_both_votes_preserve_the_issued_calls(self):
        task = edit.TASK.encode()
        self.assertNotIn(TOKEN.encode(), task)
        for allow in (False, True):
            data = b'1 open 3 4096 %d\n' % len(task) + task
            for turn in range(1, 4):
                body = encode(packet(turn, allow)).encode()
                data += b'%d model %d\n' % (2*turn, len(body)) + body
                if turn < 3:
                    seq, req, model, action, name, args = proposal(turn == 1)
                    data += b'%d approve %d %d %d %d %d\n' % (seq, req, model, action, len(name), len(args)) + name + args
            f = edit.Fixture(TOKEN, allow)
            out = BytesIO()
            counts = attempt_wire.serve(BytesIO(data), out, requests=3, max_tokens=4096, task=task,
                                        authorize=f.authorize, exchange=f.exchange)
            self.assertEqual(counts, (3, 1 + int(allow), int(not allow)))
            out.seek(0)
            for turn in range(1, 4):
                vote = b'no' if turn == 2 and not allow else b'yes'
                self.assertEqual(out.readline(), b'%d %s\n' % (2*turn-1, vote))
                seq, kind, length = out.readline().split()
                self.assertEqual((int(seq), kind), (2*turn, b'model'))
                choice, = json.loads(out.read(int(length)))['choices']
                if turn < 3:
                    self.assertEqual(choice['message'], assistant(turn == 1))
                else:
                    self.assertEqual(choice['finish_reason'], 'stop')
                    self.assertIn('matched' if allow else 'denied', choice['message']['content'])
            self.assertEqual(out.read(), b'')
            facts = f.finish()
            self.assertEqual((facts['requests'], facts['allowed'], facts['denied']), counts)
            self.assertEqual(facts['read_code'], 'none' if allow else 'read_open')
            self.assertNotIn(TOKEN, encode(facts))
            self.assertNotIn(NAME, encode(facts))
            with self.assertRaises(ValueError):
                f.finish()

    def test_no_implicit_approval_or_replay(self):
        for index, bad in [(0, 1), (1, 1), (2, 3), (3, 2), (4, b'bash'), (4, b'commit'),
                           (5, b'{}'), (5, proposal(True)[5].replace(b'false', b'true')),
                           (5, proposal(True)[5].replace(NAME.encode(), b'other'))]:
            f = prior(1, True)
            f.exchange(encode(packet(1, True)).encode())
            changed = list(proposal(True))
            changed[index] = bad
            self.assertFalse(f.authorize(*changed))
            self.assertFalse(f.authorize(*proposal(True)))
            with self.assertRaises(ValueError):
                f.finish()
        self.assertFalse(edit.Fixture(TOKEN, True).authorize(1, 0, 0, 0, b'open', b'other'))
        self.assertFalse(prior(1, True).authorize(*proposal(True)))
        self.assertFalse(prior(2, True).authorize(*proposal(True)))

    def test_feedback_must_match_current_observation(self):
        for turn, allow, old, new in [
            (2, True, 'create_note', 'foreign_call'), (2, True, 'false', 'true'),
            (2, True, 'durability_confirmed', 'unverified'), (2, True, 'none', 'file_close'),
            (2, True, 'approved readback', 'unverified'), (2, False, 'permission denied', 'ignored'),
            (3, True, TOKEN, '0'*32), (3, True, 'false', '0'), (3, True, 'bytes', 'no_bytes'),
            (3, False, 'read_open', 'read_io'), (3, False, 'none', 'file_close')]:
            with self.subTest(turn=turn, allow=allow, old=old):
                f = prior(turn, allow)
                p = packet(turn, allow)
                last = p['messages'][-1]
                altered = json.loads(encode(last).replace(old, new))
                self.assertNotEqual(encode(last), encode(altered))
                p['messages'][-1] = altered
                with self.assertRaises(ValueError):
                    f.exchange(encode(p).encode())
                with self.assertRaises(ValueError):
                    f.exchange(encode(packet(turn, allow)).encode())
                with self.assertRaises(ValueError):
                    f.finish()

    def test_native_history_and_roles_must_be_unchanged(self):
        for turn in (2, 3):
            for allow in (True, False):
                packet_data = packet(turn, allow)
                for bad in [packet_data['messages'][:-1], packet_data['messages'][:-2] + [packet_data['messages'][-1]],
                            packet(turn, not allow)['messages'], packet_data['messages'] + [packet_data['messages'][-1]]]:
                    f = prior(turn, allow)
                    with self.assertRaises(ValueError):
                        f.exchange(encode(dict(packet_data, messages=bad)).encode())

    def test_reject_disclosed_nonce_bad_grant_and_invalid_frames(self):
        for token, allow in [(TOKEN.upper(), True), (TOKEN[:-1], False), (TOKEN, 1), (TOKEN+'0', False)]:
            with self.assertRaises(ValueError):
                edit.Fixture(token, allow)
        initial = encode(packet(1, True)).encode()
        for bad in [b'{}', b'[]', b'x'*262145, b'{"model":0,'+initial[1:], initial.replace(b'high', b'low'),
                    initial.replace(b'offline', TOKEN.encode()), initial.replace(b'write_file', b'bash')]:
            with self.assertRaises(ValueError):
                prior(1, True).exchange(bad)


if __name__ == '__main__':
    unittest.main()
