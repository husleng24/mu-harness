"""In-memory authenticated control with an invented private task and no live provider."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch
import unittest

import heldout_link as link
from linked_host import endpoint, study_tls


def assignment():
    return dict(slot='V1', id='invented-private-task', image='public.ecr.aws/d3j8x8q7/swe-bench-202605:example',
                disk=dict(config_sha256='a'*64, disk_sha256='b'*64, bytes=512),
                identity=dict(head='4'*40, tree='5'*40, disk_sha256='b'*64, clean=True),
                checksum='e'*64, f2p_total=1, p2p_total=2, start_sha256='d'*64, input_sha256='b'*64,
                image_sha256='a'*64, prompt_sha256='2'*64, verifier_sha256='3'*64)


class PrivateControl(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        client, server = tmp/'client', tmp/'server'
        client.mkdir(mode=0o700)
        server.mkdir(mode=0o700)
        pin = endpoint.identity(client)
        endpoint.identity(server)
        run = '9123'
        self.control = link.Calibration(server, run, pin, 'V1')
        self.tls = study_tls.Server(*endpoint.private(server), endpoint.private(client)[0].read_bytes(),
                                    run, self.control.handle)
        self.channel = study_tls.Client(*endpoint.private(client), endpoint.private(server)[0].read_bytes(),
                                        run, self.tls.step)

    def test_only_selected_input_and_private_result_cross_the_authenticated_channel(self):
        spec = assignment()

        closed = threading.Event()

        def serve(*args, **kwargs):
            self.assertTrue(closed.wait(5))
            return self.tls.receipt()

        def measure(selected):
            self.assertEqual(selected, spec)
            return b'private grade result'

        with patch.object(endpoint, 'serve', side_effect=serve), ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.control.measure, measure)
            try:
                raw, proof = link.calibrate(self.channel, spec)
            finally:
                closed.set()
            self.assertEqual(future.result(timeout=2), proof)
        self.assertTrue(self.control.finished)
        self.assertEqual(raw, b'private grade result')
        self.assertEqual(proof, self.tls.receipt())
        self.assertNotIn(spec['id'], str(proof))
        self.assertNotIn(raw.decode(), str(proof))
        with self.assertRaises(ValueError):
            self.control.handle(b'poll')

    def test_invalid_assignment_never_starts_work(self):
        spec = assignment()
        for invalid in [dict(spec, slot='T1'), dict(spec, slots=['V2']), dict(spec, id='../other'),
                        dict(spec, disk=dict(spec['disk'], other='private')),
                        dict(spec, identity=dict(spec['identity'], clean=False)),
                        dict(spec, p2p_total=True), dict(spec, image='other:bad')]:
            with self.assertRaises(ValueError):
                self.control.handle(b'calibrate '+link.encode(invalid))
        for invalid in (b'poll', b'begin', b'calibrate {}', b'calibrate '+b'a'*16385):
            with self.assertRaises(ValueError):
                self.control.handle(invalid)
        self.assertFalse(self.control.started.is_set())

    def test_repeated_request_or_vote_cannot_run_a_second_control(self):
        self.control.started.set()
        for request in (b'calibrate '+link.encode(assignment()), b'start', b'grade', b'1 yes'):
            with self.assertRaises(ValueError):
                self.control.handle(request)


if __name__ == '__main__':
    unittest.main()
