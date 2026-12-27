"""In-memory authenticated control with an invented private task and no live provider."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch
import unittest

import heldout_link as link
import runner_holdout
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

    def test_isolated_runner_entry_imports_without_a_source_tree_on_pythonpath(self):
        help_text = subprocess.check_output([sys.executable, '-IB', link.__file__, '--help'],
                                            cwd=self.control.folder)
        self.assertIn(b'--prepared', help_text)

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

    def test_runner_releases_only_tls_receipt_after_private_pair_and_key_cleanup(self):
        server = self.control.folder
        _, key = endpoint.private(server)
        spec = assignment()
        closed = threading.Event()
        def serve(folder, run, pin, *, delivery):
            self.assertIs(delivery, self.control)
            self.assertTrue(closed.wait(5))
            return self.tls.receipt()

        with patch.object(runner_holdout, 'require_guest'), patch.object(endpoint, 'serve', side_effect=serve), \
                patch.object(runner_holdout, 'measure', return_value=b'private result') as measure, \
                ThreadPoolExecutor(1) as pool:
            work = pool.submit(link.run, self.control, prepared=server.parent/'public')
            try:
                raw, proof = link.calibrate(self.channel, spec)
                self.assertFalse((server/'checked.json').exists())
            finally:
                closed.set()
            work.result(timeout=3)
        measure.assert_called_once_with(server, spec, prepared=server.parent/'public')
        self.assertEqual(raw, b'private result')
        self.assertFalse(key.exists())
        self.assertEqual((server/'checked.json').read_bytes(), link.encode(proof)+b'\n')

    def test_calibration_consumes_only_boot_and_never_refetches_on_bad_restore(self):
        import runner_cache
        project = self.control.folder
        prepared = project.parent/'tools-only'
        with patch.object(runner_cache, 'consume_tools') as use, \
                patch.object(runner_holdout.fetch, '_alpine') as alpine, \
                patch.object(runner_holdout.workspace, 'prepare_disk') as disk, \
                patch.object(runner_holdout.fetch, '_download') as source:
            use.side_effect = ValueError
            with self.assertRaises(ValueError):
                runner_holdout.provision(project, assignment(), prepared=prepared)
            disk.assert_not_called()
            source.assert_not_called()
            use.side_effect = None
            runner_holdout.provision(project, assignment(), prepared=prepared)
            use.assert_called_with(prepared, project, client=None)
            alpine.assert_not_called()
            disk.assert_called_once()
            source.assert_called_once()

    def test_study_uses_only_shared_tools_and_one_assignment_without_disk_restore(self):
        import native_runner as runner
        from unittest.mock import Mock
        project = self.control.folder
        spec = assignment()
        session = Mock()
        session.receive_assignment.return_value = spec
        tools = project.parent/'public'
        with patch.object(runner.runner_cache, 'consume') as original_disk, \
                patch.object(runner.runner_cache, 'consume_tools') as shared, \
                patch.object(runner_holdout.workspace, 'prepare_disk') as disk, \
                patch.object(runner_holdout.fetch, '_download'), \
                patch.object(runner_holdout, 'launch_input', return_value=(b'task', {})) as launch:
            with self.assertRaises(ValueError):
                runner.prepare(project.parent, project, None, 'V1', session)
            session.receive_assignment.assert_not_called()
            self.assertEqual(runner.prepare(project.parent, project, tools, 'V1', session), (spec, b'task', {}))
            session.receive_assignment.assert_called_once()
            original_disk.assert_not_called()
            shared.assert_called_once_with(tools, project, client=project.parent)
            disk.assert_called_once()
            launch.assert_called_once_with(project, spec)
            self.assertEqual(link.grader.v.parse((project/'project.json').read_bytes()),
                             {k:spec['identity'][k] for k in ('head', 'tree', 'disk_sha256')})

    def test_runner_stops_before_connection_and_rejects_extra_public_data(self):
        server = self.control.folder
        _, key = endpoint.private(server)
        with patch.object(runner_holdout, 'require_guest', side_effect=ValueError), \
                patch.object(self.control, 'measure') as measure:
            with self.assertRaises(ValueError):
                link.run(self.control)
            measure.assert_not_called()
        self.assertFalse(key.exists())
        with patch.object(runner_holdout, 'require_guest'), \
                patch.object(self.control, 'measure', return_value=dict(run='9123', task=assignment())):
            with self.assertRaises(ValueError):
                link.run(self.control)
        self.assertFalse((server/'checked.json').exists())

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
