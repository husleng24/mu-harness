"""Two trusted endpoints, a temporary real ledger and synthetic protocol bytes. No sockets."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from queue import Queue
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import native_channel as link
from goal import test_attempt
from goal.test_attempt import v, request, response, encode


def conversation():
    task = b'public'
    prompt = request()
    prompt['messages'][1]['content'] = v.canonical(dict(task=task.decode(), workspace_rules=None))
    first = encode(prompt)
    proposal = response()['choices'][0]['message']
    payload = proposal['tool_calls'][0]['function']['arguments'].encode()
    denied = v.canonical(dict(status='denied', output='permission denied'))
    prompt['messages'].extend([proposal, dict(role='tool', tool_call_id='call_0', content=denied)])
    second = encode(prompt)
    return [b'1 open 70 4096 6\n'+task, b'2 model %d\n' % len(first)+first,
            b'3 approve 2 1 1 9 %d\nread_file' % len(payload)+payload, b'4 model %d\n' % len(second)+second]


class LinkedNative(unittest.TestCase):
    def setUp(self):
        self.case = test_attempt.Attempt()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.gate = self.case.start()
        self.case.send.side_effect = [(200, encode(response())), (200, encode(response('done')))]
        self.writes = []

    def approve(self, *fields):
        self.writes.append(fields)
        return fields[0] == 1

    def test_denial_observed_before_next_response_and_close(self):
        to_guest, to_mac = Queue(1), Queue(1)
        frames = conversation()
        votes, seen = [], []
        reader, writer = BytesIO(b''.join(frames)), BytesIO()

        def on_vote(*fields):
            votes.append(fields)
            return True

        def guest(frame):
            seen.append(frame)
            to_mac.put(frame, timeout=2)
            return to_guest.get(timeout=2)

        def run():
            try:
                return link.serve(reader, writer, guest, requests=70, max_tokens=4096, task=b'public', on_vote=on_vote)
            finally:
                to_mac.put(None, timeout=2)

        def desktop(reply):
            if reply:
                rows = self.case.book.native_intents(v.ORDER[0])
                self.assertEqual(len(rows), len(seen))
                self.assertIsNone(self.case.book.status()['pending'])
                to_guest.put(reply, timeout=2)
            return to_mac.get(timeout=2)

        with ThreadPoolExecutor(1) as pool:
            process = pool.submit(run)
            counts = link.supervise(self.gate, desktop, task=b'public', authorize=self.approve, record=lambda _: True)
            self.assertEqual(counts, (2, 0, 1))
            self.assertEqual(process.result(timeout=2), counts)
        self.assertEqual([(*f, f[0] == 1) for f in self.writes], votes)
        self.assertEqual(seen, frames)
        self.assertIn(b'3 no\n4 model ', writer.getvalue())
        self.assertEqual(self.case.send.call_count, 2)

    def test_no_side_effect_from_surplus_batched_record(self):
        first, model, proposal, _ = conversation()
        incoming = iter([first, model+proposal])
        with self.assertRaises(ValueError):
            link.supervise(self.gate, lambda _: next(incoming), task=b'public', authorize=self.approve,
                           record=lambda _: True)
        self.assertEqual(len(self.writes), 1)
        self.case.send.assert_not_called()
        self.assertFalse(self.case.book.events(v.ORDER[0]))

    def test_loss_after_settlement_never_reissues_model_request(self):
        first, second, *_ = conversation()
        pending = iter([first, second])

        def disconnect(_):
            try:
                return next(pending)
            except StopIteration:
                raise TimeoutError

        with self.assertRaises(TimeoutError):
            link.supervise(self.gate, disconnect, task=b'public', authorize=self.approve, record=lambda _: True)
        with self.assertRaises(test_attempt.meter.Stopped):
            self.gate.exchange(encode(request()))
        self.assertEqual(len(self.case.book.events(v.ORDER[0])), 1)
        self.assertEqual(self.case.send.call_count, 1)

    def test_failed_local_gate_or_different_decision_cannot_release_action(self):
        for reply, accept in ((b'1 yes\n', False), (b'2 yes\n', True), (b'1 yes\n1 yes\n', True)):
            target = BytesIO()
            with self.assertRaises(ValueError):
                link.serve(BytesIO(conversation()[0]), target, lambda _: reply, requests=70,
                           max_tokens=4096, task=b'public', on_vote=lambda *args: accept)
            self.assertEqual(target.getvalue(), b'')


if __name__ == '__main__':
    unittest.main()
