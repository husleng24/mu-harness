"""In-memory CLI relay using the production guest encoding, with no live endpoint."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from queue import Queue
import base64
import hashlib
import unittest
from unittest.mock import Mock
import cli_frames as link
import guest


class Relay(unittest.TestCase):
    def run_pair(self, body, event, response, scope):
        questions, answers = Queue(), Queue()
        observations = {'action': 'b'*64}
        task = b'fixture'
        def request(outgoing):
            if outgoing != b'start':
                key, answer = outgoing.split(b' ', 1)
                reply = BytesIO()
                guest.write_reply(reply, key, answer, hashlib.sha256(answer).hexdigest())
                answers.put(reply.getvalue())
            return questions.get(timeout=3)

        class Port:
            def write(self, data):
                kind, key, frame = data.removesuffix(b'\n').split(b' ')
                assert len(data) <= guest.BODY_BYTES+80 and kind == b'EXCHANGE'
                questions.put(key+b' '+base64.b64decode(frame, validate=True))
                return len(data)

            def flush(self):
                pass

            def readline(self, limit):
                data = answers.get(timeout=3)
                assert len(data) < limit
                return data

        post = Mock(side_effect=[response, b'done'])
        vote = Mock(return_value=scope)
        channel = link.Console(Port(), Port())
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(link.desktop, request, task, post, vote)
            channel.open(task)
            self.assertEqual(channel.post(body, {}), response)
            self.assertEqual(channel.vote(event), (scope or 'deny').encode())
            self.assertEqual(channel.post(b'follow', observations), b'done')
            questions.put(b'closed')
            self.assertEqual(future.result(timeout=3), (2, int(bool(scope)), int(not scope)))
        self.assertEqual([tuple(c.args) for c in post.call_args_list], [(body, {}), (b'follow', observations)])
        vote.assert_called_once_with(event)

    def test_exact_limits_single_effect_and_distinct_git_vote(self):
        self.run_pair(b'x'*guest.BODY_BYTES, b'y'*guest.BODY_BYTES, b'v'*guest.STREAM_BYTES, 'git')
        self.run_pair(b'body', b'{}', b'data: text\n\n', None)

    def test_no_retry_or_partial_release_on_short_transport(self):
        writer = BytesIO()
        client = link.Console(BytesIO(), writer)
        with self.assertRaises(ValueError):
            client.open(b'task')
        original = writer.getvalue()
        self.assertTrue(original)
        with self.assertRaises(ValueError):
            client.open(b'task')
        self.assertEqual(writer.getvalue(), original)

    def test_invalid_piece_cannot_start_a_model_request(self):
        start = link.key(1)+b' O'+hashlib.sha256(b'task').digest()
        part = link.key(2)+b' M'+link._piece(b'x'*(link.PART+1), 0, link.PART)
        for bad in (b'closed', part, link.key(3)+part[len(link.key(2)):],
                    link.key(3)+b' V'+link._piece(b'vote', 0, link.PART)):
            post, vote = Mock(), Mock()
            with self.assertRaises(ValueError):
                link.desktop(Mock(side_effect=[start, part, bad]), b'task', post, vote)
            post.assert_not_called()
            vote.assert_not_called()

    def test_unapproved_routes_and_partial_votes_never_release(self):
        first = link.key(1)+b' O'+hashlib.sha256(b'task').digest()
        model = link.key(2)+b' M'+link._piece(b'{}\nmodel', 0, link.PART)
        vote = link.key(3)+b' V'+link._piece(b'callback', 0, link.PART)
        for invalid in (True, 'review', 'other'):
            with self.assertRaises(ValueError):
                link.desktop(Mock(side_effect=[first, model, vote]), b'task',
                             Mock(return_value=b'reply'), Mock(return_value=invalid))
        for kind, raw in [(b'partial', b'git'), (b'V', b'open'), (b'V', b'next'), (b'O', b'execute')]:
            with self.assertRaises(ValueError):
                link.answer(2, kind, raw)
        request = Mock(side_effect=[first, model, link.key(3)+b' V'+link._piece(b'x'*(link.PART+1), 0, link.PART),
                                    b'closed'])
        decide = Mock()
        with self.assertRaises(ValueError):
            link.desktop(request, b'task', Mock(return_value=b'reply'), decide)
        decide.assert_not_called()

    def test_repeated_fetch_does_not_repeat_a_payment(self):
        first = link.key(1)+b' O'+hashlib.sha256(b'task').digest()
        model = link.key(2)+b' M'+link._piece(b'{}\nmodel', 0, link.PART)
        fetch = b' Q'+link.COUNT.pack(link.REPLY)
        post = Mock(return_value=b'x'*(3*link.REPLY))
        with self.assertRaises(ValueError):
            link.desktop(Mock(side_effect=[first, model, link.key(3)+fetch, link.key(4)+fetch]), b'task', post, Mock())
        post.assert_called_once_with(b'model', {})


if __name__ == '__main__':
    unittest.main()
