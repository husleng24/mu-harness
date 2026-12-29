"""Local TLS peers only. Never start the public route or contact a real account."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import http.client
from pathlib import Path
import tempfile
from threading import Event, Thread
import unittest
from unittest.mock import patch

from . import link


class Study(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(link, 'POLL_SECONDS', 0.05))

    @classmethod
    def setUpClass(cls):
        base = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.left, cls.right = base/'left', base/'right'
        for folder in (cls.left, cls.right):
            folder.mkdir(mode=0o700)
            link.identity(folder)
        cls.pin = (cls.left/'endpoint.pem').read_bytes()
        cls.remote = (cls.right/'endpoint.pem').read_bytes()

    @contextmanager
    def peers(self, worker, count=1, *, wrong_run=False, change=None):
        relay = link._Relay()
        server = link.tls.Server(*link.endpoint.private(self.right), self.pin, '103', relay.handle)
        self.frames = []

        def post(raw):
            self.frames.append(raw)
            reply = server.step(raw)
            return change(len(self.frames), reply) if change else reply

        client = link.tls.Client(*link.endpoint.private(self.left), self.remote, '104' if wrong_run else '103', post)
        with ThreadPoolExecutor(max_workers=1) as pool:
            outcome = pool.submit(relay.run, worker, count)
            try:
                yield client
                self.assertIsNone(outcome.result(timeout=2))
                self.assertTrue(server.done)
                self.assertEqual(self.proof, server.receipt())
            finally:
                relay.failed.set()

    def test_sequential_independent_calibrations(self):
        inputs = [bytes(range(256))*4200, b'private-second-case']
        seen = []

        def worker(kind, raw, session):
            self.assertEqual(kind, 'calibrate')
            seen.append(raw)
            return b'graded:'+raw

        with self.peers(worker, 2) as channel:
            packets = [inputs[0], lambda: inputs[1]]
            result, self.proof = link._run(channel, 'calibrate', packets)
        self.assertEqual(seen, inputs)
        self.assertEqual(result, [b'graded:'+b for b in inputs])
        self.assertNotIn(inputs[1], b''.join(self.frames))

    def test_client_must_close_before_independent_grading(self):
        receipt = b'review'*190000
        grader = b'isolated grader'*90000
        for delivered in (True, False):
            seen = []

            def worker(kind, bundle, session):
                self.assertEqual((kind, bundle), ('trial', b'no-grader'))
                self.assertTrue(session.admit(b'launch'))
                self.assertEqual(session.exchange(1, b'check'), (200, b'final'))
                if delivered:
                    self.assertTrue(session.export(b'patch'))
                seen.append('clean')
                self.assertEqual(session.grading_input(receipt), grader)
                return b'grade'

            def judge(raw):
                self.assertEqual(raw, receipt)
                self.assertEqual(seen, ['clean'])
                seen.append('grader')
                return grader

            with self.peers(worker) as channel:
                result, self.proof = link._run(channel, 'trial', [b'no-grader'], admit=lambda b: True,
                    exchange=lambda n, b: b'final', authorize=lambda item, pin: False,
                    export=lambda data: True, grader=judge)
            self.assertEqual(result, [b'grade'])
            self.assertEqual(seen, ['clean', 'grader'])
            self.assertNotIn(grader[:200], b''.join(self.frames))

    def test_no_grader_without_trial_or_reentry_after_grading(self):
        for state in ('trial', 'calibrate', 'closed', 'failed', 'grading'):
            with self.assertRaises(ValueError):
                link.Session(state, self.fail).grading_input(b'early')
        with self.assertRaises(ValueError):
            link.Session('grading', self.fail).exchange(1, b'no')

    def test_trial_one_vote_one_model_and_separate_export(self):
        digest = 'd'*64
        item = dict(request=2, model=1, action=1, tool='apply_edits', args=dict(path='only'))
        calls = []
        diff = b'public diff\n'*100000

        def worker(kind, bundle, session):
            self.assertEqual((kind, bundle), ('trial', b'one'))
            self.assertTrue(session.admit(b'proof'))
            self.assertEqual(session.exchange(1, b'question'), (200, b'answer'))
            self.assertFalse(session.authorize(item, digest))
            self.assertTrue(session.export(diff))
            return b'private receipt'

        def exchange(seq, body):
            calls.append((seq, body))
            return b'answer'

        def vote(review, fingerprint):
            calls.append((review, fingerprint))
            return False

        with self.peers(worker) as channel:
            result, self.proof = link._run(channel, 'trial', [b'one'], admit=lambda b: b==b'proof',
                exchange=exchange, authorize=vote, export=lambda body: body==diff)
        self.assertEqual(calls, [(1, b'question'), (item, digest)])
        self.assertEqual(result, [b'private receipt'])

    def test_calibration_never_requests_a_vote_or_model(self):
        def worker(kind, bundle, session):
            session.exchange(1, b'bad')
            raise AssertionError

        with self.assertRaises(ValueError), self.peers(worker) as channel:
            link._run(channel, 'calibrate', [b'one'])

    def test_early_close_wrong_identity_or_corrupt_record_never_opens_case(self):
        calls = []
        for opts in (dict(wrong_run=True), dict(change=lambda i, body: body[:-1] if i==4 else body)):
            with self.subTest(opts=opts.keys()), self.assertRaises(ValueError), self.peers(
                    lambda *args: calls.append(True), **opts) as channel:
                link._run(channel, 'calibrate', [b'one'])
        self.assertFalse(calls)

    def test_no_exchange_after_denial_or_duplicate(self):
        for admit in (False, True):
            calls = []

            def worker(kind, bundle, session):
                session.admit(b'launch')
                session.exchange(1, b'first')
                session.exchange(1, b'duplicate')
                return b'impossible'

            def exchange(seq, data):
                calls.append(data)
                return b'answer'

            with self.subTest(admit=admit), self.assertRaises(ValueError), self.peers(worker) as channel:
                link._run(channel, 'trial', [b'one'], admit=lambda b: admit, exchange=exchange,
                          authorize=lambda *args: False, export=lambda b: False)
            self.assertEqual(calls, [b'first'] if admit else [])

    def test_identical_package_not_launched_twice(self):
        calls = []

        def worker(kind, raw, session):
            calls.append(raw)
            return b'ok'

        with self.assertRaises(ValueError), self.peers(worker, 2) as channel:
            link._run(channel, 'calibrate', [b'same', b'same'])
        self.assertEqual(calls, [b'same'])

    def test_public_calls_use_one_ephemeral_pair_and_require_closure(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        left, right = root/'mac', root/'runner'
        left.mkdir(mode=0o700)
        right.mkdir(mode=0o700)
        pin = link.identity(left)
        c, ready, closed = link.endpoint, Event(), Event()
        peers = []

        def serve(folder, run, mac, *, delivery):
            self.assertEqual((folder, run, mac), (right, '103', pin))
            link.identity(right)
            c.publish(left/'ready.json', dict(run=run, host='loopback.trycloudflare.com',
                                            certificate=(right/'endpoint.pem').read_text()))
            peers.append(link.tls.Server(*c.private(right), (left/'endpoint.pem').read_bytes(), run, delivery.handle))
            ready.set()
            self.assertTrue(closed.wait(4))
            return peers[0].receipt()

        def post(host, packet, maximum, *, initial):
            self.assertEqual(host, 'loopback.trycloudflare.com')
            cert, data = c.unpack(packet, pin, maximum)
            self.assertEqual(cert, (left/'endpoint.pem').read_bytes())
            payload = peers[0].step(data)
            if peers[0].done:
                closed.set()
            return payload

        self.enterContext(patch.object(c, 'serve', side_effect=serve))
        self.enterContext(patch.object(c, 'post', side_effect=post))
        with ThreadPoolExecutor(max_workers=1) as pool:
            job = pool.submit(link.runner, right, '103', pin, lambda kind, raw, s: b'proof '+raw, count=2)
            try:
                self.assertTrue(ready.wait(2))
                receipts, proof = link.calibrations(left, '103', [b'one', b'two'])
                self.assertEqual(receipts, [b'proof one', b'proof two'])
                self.assertEqual(proof, job.result(timeout=3))
            finally:
                closed.set()
        for directory in (left, right):
            self.assertFalse((directory/'endpoint.key').exists())
        self.assertRaises(ValueError, link.runner, right, '103', pin, lambda *_: b'no')

    def test_terminal_after_worker_error_and_failed_attempt(self):
        relay = link._Relay()
        relay._idle = 0
        self.assertRaises(ValueError, relay.handle, link.PROBE)
        calls = []
        def send(body):
            calls.append(body)
            return b'yes'
        session = link.Session('trial', send)
        session.admit(b'fixed')
        self.assertRaises(ValueError, session.exchange, 2, b'out of order')
        self.assertRaises(ValueError, session.exchange, 1, b'not a retry')
        self.assertEqual(calls, [b'launch fixed'])

    def test_local_http_lost_segment_reads_only_saved_ciphertext(self):
        c = link.endpoint
        relay = link._Relay()
        server = c.FixtureServer(('127.0.0.1', 0), c.Handler)
        server.maximum, server.pin = link.tls.MAX_FLIGHT, c.sha(self.pin)
        server.run_id, server.folder, server.delivery = '103', self.right, relay
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.enterContext(patch.object(c, 'phase'))
        self.enterContext(patch.object(c, 'connection', side_effect=lambda *_:
            http.client.HTTPConnection(*server.server_address, timeout=2)))
        original = c._http
        reads, effects = [], []

        def disrupt(host, ctx, maximum, body, headers=None, **options):
            result = original(host, ctx, maximum, body, headers, **options)
            if headers and headers['X-Mu-Part'] == '2':
                reads.append(headers['X-Mu-Flight'])
                self.assertIsNone(body)
                if len(reads) == 1:
                    raise c._LostReply()
            return result

        self.enterContext(patch.object(c, '_http', side_effect=disrupt))
        channel = link.tls.Client(*c.private(self.left), self.remote, '103',
            lambda raw: c.post('test.invalid', c.packet(raw, self.pin, link.tls.MAX_FLIGHT), link.tls.MAX_FLIGHT))

        def worker(kind, raw, session):
            effects.append(raw)
            return b'graded'

        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(relay.run, worker, 1)
            try:
                results, proof = link._run(channel, 'calibrate', [b'only'])
                pending.result(timeout=2)
            finally:
                relay.failed.set()
        self.assertEqual(results, [b'graded'])
        self.assertEqual(reads[:2], [reads[0]]*2)
        self.assertEqual(effects, [b'only'])
        self.assertEqual(proof, server.peer.receipt())
