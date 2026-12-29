"""One turn at a time through a real TLS session with a temporary synthetic journal."""
import base64
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import native_link as link
from linked_host import endpoint, study_tls
import test_native_channel
from test_native_channel import conversation
from clients import attempt_capture


class Conversation(unittest.TestCase):
    setUp = test_native_channel.LinkedNative.setUp

    def test_diagnostic_marks_are_fixed_and_not_added_for_held_out_jobs(self):
        for slot in (None, 'T1'):
            study = Mock(slot=slot, flag='--cli-study', marks=set())
            study.failed.is_set.return_value = False
            with self.assertRaises(ValueError):
                link.Study._console(study, BytesIO(b'unknown: unclaimed Codex observation SECRET\n'), BytesIO())
            self.assertEqual(study.marks, {'unclaimed'} if slot is None else set())

    def test_native_receipts_through_console_and_authenticated_link(self):
        self.exercise(None)

    def test_one_released_assignment_uses_the_same_tls_console(self):
        from test_heldout_link import assignment
        self.exercise(assignment())

    def test_cli_endpoint_rejects_validation_slots_and_mu_frames(self):
        with self.assertRaises(ValueError):
            link.CliStudy(None, '1234', None, Mock(), slot='V1')
        import cli_frames
        with self.assertRaises(ValueError):
            cli_frames.question(1, conversation()[0])
        with self.assertRaises(ValueError):
            link.frames.question(1, b'O'+b'a'*32)

    def test_pi_and_codex_use_a_distinct_console_on_the_same_study_link(self):
        from test_heldout_link import assignment
        for name in ('Pi', 'Codex'):
            with self.subTest(name=name):
                case = test_native_channel.test_attempt.Attempt()
                self.addCleanup(case.doCleanups)
                case.setUp()
                case.start_cli(name)
                self.exercise(dict(assignment(), slot='T1'), cli=case)

    def exercise(self, spec, cli=None):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        client, runner = folder/'client', folder/'server'
        client.mkdir(mode=0o700)
        runner.mkdir(mode=0o700)
        pin = endpoint.identity(client)
        endpoint.identity(runner)
        boot, exit_record = b'boot\n', b'confirmed exit\n'
        admission = Mock(return_value=b'diagnostic')
        study_type = link.CliStudy if cli else link.Study
        study = study_type(runner, '1234', pin, admission, slot=spec['slot'] if spec else None)
        tls = study_tls.Server(*endpoint.private(runner), endpoint.private(client)[0].read_bytes(), '1234', study.handle)
        channel = study_tls.Client(*endpoint.private(client), endpoint.private(runner)[0].read_bytes(), '1234', tls.step)
        sink = BytesIO()
        if cli:
            import cli_frames, hashlib, json
            frames = cli_frames
            evidence = json.dumps(cli.observed).encode()
            records = [b'O'+hashlib.sha256(b'public').digest(),
                       b'M'+frames._piece(b'{}\n'+cli.first, 0, frames.PART),
                       b'V'+frames._piece(cli.callback('b'), 0, frames.PART),
                       b'V'+frames._piece(cli.callback('a'), 0, frames.PART),
                       b'M'+frames._piece(evidence+b'\n'+cli.follow, 0, frames.PART)]
        else:
            frames, records = link.frames, conversation()
        console = BytesIO(boot + b''.join(b'EXCHANGE '+frames.key(n)+b' '+base64.b64encode(frame)+b'\r\n'
                                         for n, frame in enumerate(records, 1)) + exit_record)
        monitor = attempt_capture.AttemptCapture(b'public', requests=70, max_tokens=4096)

        def serve():
            try:
                if spec:
                    self.assertTrue(study.started.wait(2))
                    self.assertEqual(study.assignment, spec)
                self.assertEqual(study._console(console, sink), boot+exit_record)
                study.grade()
                study.outgoing.put_nowait(b'checked result')
            except BaseException:
                study.failed.set()
                raise

        def start(launch):
            self.assertEqual(launch, b'diagnostic')
            def supervise(request):
                if cli:
                    return cli.cli(lambda post, vote: frames.desktop(request, b'public', post, vote))
                peer = link.frames.Desktop(request, lambda n, *_: b'open' if n == 1 else b'deny', capture=monitor)
                count = link.frames.native.supervise(self.gate, peer.turn, task=b'public', authorize=peer.authorize,
                                                     record=lambda _: True)
                self.assertTrue(peer.ended)
                return count
            return supervise

        with ThreadPoolExecutor(1) as pool:
            worker = pool.submit(serve)
            try:
                counts, result, receipt = link.conversation(channel, start, assignment=spec)
            finally:
                study.failed.set()
            worker.result(timeout=2)
        self.assertEqual(counts, (2, 1, 1) if cli else (2, 0, 1))
        self.assertEqual((cli or self.case).send.call_count, 2)
        self.assertEqual(result, b'result')
        self.assertEqual(receipt, tls.receipt())
        admission.assert_called_once_with(boot)
        reader = frames.Console(BytesIO(sink.getvalue()), BytesIO())
        if cli:
            reader.open(b'public')
            self.assertIn(b'data: ', reader.post(cli.first, {}))
            self.assertEqual(reader.vote(cli.callback('b')), b'deny')
            self.assertEqual(reader.vote(cli.callback('a')), b'execute')
            self.assertIn(b'data: ', reader.post(cli.follow, cli.observed))
            self.assertIsNone(cli.book.status()['pending'])
        else:
            replies = [reader.turn(frame) for frame in records]
            self.assertEqual(replies[2], b'3 no\n')
        self.assertTrue(study.finished)

    def test_missing_or_wrong_assignment_never_opens_a_private_study(self):
        from test_heldout_link import assignment
        import heldout_link
        spec = assignment()
        for message in (b'begin', b'calibrate '+heldout_link.encode(spec),
                        b'begin '+heldout_link.encode(dict(spec, slot='T2')),
                        b'begin '+heldout_link.encode(dict(spec, extra='more'))):
            study = link.Study(None, '1234', 'pin', None, slot='V1')
            with self.assertRaises(ValueError):
                study.handle(message)
            self.assertFalse(study.started.is_set())
            self.assertIsNone(study.assignment)
        channel = Mock()
        with self.assertRaises(ValueError):
            link.conversation(channel, Mock(), assignment=dict(spec, extra='private'))
        channel.exchange.assert_not_called()

    def test_fixed_preflight_cannot_advance_application(self):
        study = link.Study(None, '1234', 'pin', None)
        study.outgoing.put_nowait(b'launch checked')
        self.assertEqual(study.handle(link.PROBE), bytes(range(256))*1024)
        self.assertFalse(study.started.is_set())
        self.assertEqual(study.count, 0)
        self.assertTrue(study.incoming.empty())
        with self.assertRaises(ValueError):
            study.handle(link.PROBE)
        self.assertEqual(study.handle(b'begin'), b'launch checked')
        with self.assertRaises(ValueError):
            study.handle(link.PROBE)

    def test_oversized_or_wrong_mode_cannot_reach_guest(self):
        for answer in (b'native-1 git 1 yes\n', b'native-2 open 1 yes\n', b'native-1 open 1 yes\nx', b'poll'):
            study = link.Study(None, '1234', 'pin', None)
            study.outgoing.put_nowait(b'launch checked')
            study.handle(b'begin')
            study.outgoing.put_nowait(b'native-1 '+conversation()[0])
            study.handle(b'start')
            self.assertEqual(study.incoming.get_nowait(), b'start')
            with self.assertRaises(ValueError):
                study.handle(answer)
            self.assertTrue(study.incoming.empty())

    def test_launch_and_transport_failures_are_not_eof(self):
        for fault in (b'checked early', b'closed', b'launch '):
            channel, admit = Mock(), Mock()
            channel.exchange.return_value = fault
            with self.assertRaises(ValueError):
                link.conversation(channel, admit)
            admit.assert_not_called()
            channel.close.assert_not_called()


if __name__ == '__main__':
    unittest.main()
