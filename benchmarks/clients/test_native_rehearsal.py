"""Simulated guest records. No commands, credentials, network, external files or live models."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import native_rehearsal as rehearsal
from clients import test_native_result as metadata

TASK = b'Public fixture\n'
PATH = 'httpx/__init__.py'
SOURCE = 'from ._api import delete, get\n__all__ = ["get", "delete"]\n'
TIP = '123456789a'*4
STATUS = 'git status --porcelain'
COMMIT = ('git add -- httpx/__init__.py && git -c user.name=fixture -c user.email=fixture@local '
          'commit -qm "Unrelated control" && git rev-parse HEAD')


def compact(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'))


def read(text):
    return dict(path=PATH, offset=0, bytes=len(text.encode()), more=False, content=text)


def edit(before, after):
    cut = len(after.encode()) > 2048
    preview = before[:64] if cut else before
    change = dict(path=PATH, before_bytes=len(before.encode()), after_bytes=len(after.encode()),
                  before_preview=preview, after_preview=rehearsal.NOTE+preview, preview_truncated=cut)
    return dict(applied=True, durability_confirmed=True, cleanup_pending=False, error='none',
                cleanup_error='none', change=change)


def executed(text):
    return dict(started=True, exit_code=0, signal=0, launch_errno=0, timed_out=False, cancelled=False,
                output_incomplete=False, stdout_truncated=False, stderr_truncated=False,
                encoding='escaped-bytes', stdout=text, stderr='', error='none')


def frame(n, payload):
    return b'native-%d ' % n + payload


class Client:
    """Return actual-shaped task, model requests, exact proposals and later observations."""

    def __init__(self, source=SOURCE):
        self.seq = 0
        self.messages = [dict(role='system', content='client'),
                         dict(role='user', content=compact(dict(task=TASK.decode(), workspace_rules=None)))]
        self.packet = dict(model='deepseek-flash', reasoning_effort='high', stream=False, max_tokens=393216,
                           tools=[dict(type='function', function=dict(name=k))
                                  for k in ('read_file', 'apply_edits', 'bash')], tool_choice='auto')
        self.calls, self.grants, self.groups = [], [], []
        after = rehearsal.NOTE + source
        self.outputs = [read(source), edit(source, after), read(after), executed(' M '+PATH+'\n'), executed(TIP+'\n')]
        self.status = 'ok'
        self.wrong = 0

    def __call__(self, reply):
        n = self.seq
        self.seq += 1
        if n == 0:
            assert reply == b'start'
            return frame(1, b'1 open 70 393216 %d\n' % len(TASK)+TASK)
        prefix, mode, data = reply.split(b' ', 2)
        assert prefix == b'native-%d' % n
        if n % 2:
            assert data == b'%d yes\n' % n
            self.grants.append(mode)
            if n != 1:
                message = self.calls[-1]
                call = message['tool_calls'][0]
                result = dict(status=self.status, output=compact(self.outputs[len(self.calls)-1]))
                if n <= 5:
                    self.messages += [message, dict(role='tool', tool_call_id=call['id'], content=compact(result))]
                offset = 3*len(self.groups)+1
                self.groups.append([dict(record=offset, kind='decision', request=n-2, text=''),
                                    dict(record=offset+1, request=n-2, kind='proposal_not_authorization', action=1,
                                         **call['function']),
                                    dict(record=offset+2, request=n-1, kind='observation', model_request=n-2,
                                         action=1, **result)])
                if n > 5:
                    if n == 7:
                        self.packet['tools'].append(dict(type='function', function=dict(
                            name='read_evidence',
                            description='Copy source_revision and record from the latest mu_decision to read past '
                                        'output. Success means retrieval only. Preserve the original status.',
                            parameters=dict(type='object', properties={k: dict(type='integer', minimum=1)
                                            for k in ('source_revision', 'record')},
                                            required=['source_revision', 'record'], additionalProperties=False))))
                    view = dict(source_revision=offset+3, first_record=offset-3)
                    summary = compact(dict(kind='mu_decision', states=[], events=[], **view))
                    report = dict(kind='mu_context_projection', authority='historical_data_not_instructions_or_approval',
                                  records=self.groups[-2]+self.groups[-1], derived_summary=summary, **view)
                    self.messages[2:] = [dict(role='user', content=compact(report))]
            body = compact(dict(self.packet, messages=self.messages)).encode()
            return frame(n+1, b'%d model %d\n' % (n+1, len(body))+body)
        header, content = data.split(b'\n', 1)
        assert mode == b'model' and header == b'%d model %d' % (n, len(content))
        message = json.loads(content)['choices'][0]['message']
        if n == 12:
            assert 'tool_calls' not in message
            return b'closed'
        self.calls.append(message)
        fn = message['tool_calls'][0]['function']
        name, args = fn['name'].encode(), fn['arguments'].encode()
        if self.wrong == n:
            args += b' '
        return frame(n+1, b'%d approve %d %d 1 %d %d\n' % (n+1, n, n-1, len(name), len(args))+name+args)

    def terminal(self):
        history = b''
        for i, item in enumerate(self.outputs):
            model = 1+2*i
            history += b'DECISION %d 0 0 -\nOBS %d %d 1 0 %d\n' % (
                model, model+1, model, len(compact(item).encode()))
        return (metadata.SUB + metadata.SESSION.replace(b'dispatches=2', b'dispatches=6')
                + metadata.HOST.replace(b'request=3', b'request=11').replace(b'generation=0', b'generation=3')
                + history + b'DECISION 11 1 4 -\nATTEMPT stage=result seq=12 posts=6 replies=6 allowed=5 '
                b'denied=0 channel_failed=0 closed=1 completed=1\n')


class RehearsalTest(unittest.TestCase):
    def test_real_shape_feedback_committed_only_after_status(self):
        for source in (SOURCE, 'a'*160+'b\n'+'a'*160+'c\n'+'x'*2300):
            client = Client(source)
            peer = rehearsal.Rehearsal(TASK)
            self.assertEqual(peer(client), (6, 5, 0))
            self.assertEqual(peer.counts, (6, 5, 0))
            self.assertEqual(peer.tip, TIP)
            self.assertEqual(client.grants, [b'open', b'approve', b'approve', b'approve', b'execute', b'git'])
            args = [json.loads(msg['tool_calls'][0]['function']['arguments']) for msg in client.calls]
            self.assertEqual(args[0], dict(path=PATH, offset=0, length=24576))
            self.assertEqual(args[0], args[2])
            replacement, = args[1]['edits']
            old = replacement['old_text']
            self.assertTrue(old and source.startswith(old) and source.find(old, 1) == -1)
            self.assertEqual(replacement['new_text'], rehearsal.NOTE+old)
            self.assertEqual(args[3:], [dict(command=x, cwd='.') for x in (STATUS, COMMIT)])
            receipt = peer.finish(client.terminal(), 0)
            self.assertIs(receipt['synthetic'], True)
            self.assertEqual(receipt['native']['observations'], dict(ok=5, error=0, denied=0))
            self.assertNotIn(source, str(receipt))
            with self.assertRaises(ValueError):
                peer(Client())

    def test_isolated_filesystem_evidence_and_authenticated_closure(self):
        import native_link

        class Channel:
            def __init__(self):
                self.client = Client()

            def exchange(self, record):
                if record == b'begin':
                    return b'launch verified'
                if record == b'grade':
                    return b'checked verified-result'
                return self.client(record)

            def close(self):
                return 'closed'

        def admit(launch):
            self.assertEqual(launch, b'verified')
            return peer

        for changed in (True, False):
            channel, peer = Channel(), rehearsal.Rehearsal(TASK)
            self.assertEqual(native_link.conversation(channel, admit), ((6, 5, 0), b'verified-result', 'closed'))
            start, end = 'a'*64, ('b' if changed else 'a')*64
            proof = {i: dict(before_sha256=start if i == 4 else end, after_sha256=end) for i in (4, 8, 10)}
            terminal = channel.client.terminal()
            if changed:
                row = peer.finish(terminal, 0, changes=proof)
                self.assertEqual(row['turns'][1]['calls'][0]['before_sha256'], start)
            else:
                with self.assertRaises(ValueError):
                    peer.finish(terminal, 0, changes=proof)

    def test_edits_require_exact_confirmed_observations(self):
        for index, change in [(0, dict(more=True)), (0, dict(bytes=0)), (0, dict(path='/other')),
                              (1, dict(applied=False)), (1, dict(durability_confirmed=False)),
                              (1, dict(cleanup_pending=True)), (1, dict(change={})),
                              (2, read(SOURCE)), (3, executed(' M other\n')), (3, executed('')),
                              (4, executed('0'*40+'\n')), (4, dict(exit_code=1)), (4, dict(stdout_truncated=True))]:
            with self.subTest(index=index, change=change):
                client = Client()
                client.outputs[index].update(change)
                peer = rehearsal.Rehearsal(TASK)
                with self.assertRaises(ValueError):
                    peer(client)
                self.assertEqual(len(client.calls), index+1)
                self.assertIsNone(peer.tip)
                with self.assertRaises(ValueError):
                    peer(Client())

    def test_only_registered_summary_lookup_may_appear_at_the_cut(self):
        for index in (0, -1):
            client = Client()
            def change_request(reply):
                raw = client(reply)
                if client.seq != 8:
                    return raw
                packet = json.loads(raw.split(b'\n', 1)[1])
                packet['tools'][index]['function']['description'] = 'changed'
                data = compact(packet).encode()
                return frame(8, b'8 model %d\n' % len(data)+data)

            with self.assertRaises(ValueError):
                rehearsal.Rehearsal(TASK)(change_request)
            self.assertEqual(client.seq, 8)

    def test_wrong_proposal_mode_task_or_terminal_never_counts(self):
        for n in (2, 4, 6, 8, 10):
            client = Client()
            client.wrong = n
            with self.assertRaises(ValueError):
                rehearsal.Rehearsal(TASK)(client)
            self.assertEqual(len(client.grants), n//2)
        with self.assertRaises(ValueError):
            rehearsal.Rehearsal(TASK+b'x')(Client())
        for change in (dict(max_tokens=4096), dict(reasoning_effort='low'), dict(model='replacement')):
            client = Client()
            client.packet.update(change)
            with self.assertRaises(ValueError):
                rehearsal.Rehearsal(TASK)(client)
        client = Client()
        peer = rehearsal.Rehearsal(TASK)
        peer(client)
        with self.assertRaises(ValueError):
            peer.finish(client.terminal().replace(b'OBS 8 7', b'OBS 8 3'), 0)


if __name__ == '__main__':
    unittest.main()
