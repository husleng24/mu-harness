"""Unprivileged peer controls for reservation, receipt and interruption points."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from r58_r60 import bridge, budget, ledger, runner


class BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.peer = Path(os.environ['MU_R58_PEER']).resolve()
        cls.report = bridge.control(cls.peer)

    def test_verify_without_a_peer(self):
        copy = json.loads(json.dumps(self.report))
        with patch.object(runner, 'run', side_effect=AssertionError):
            bridge.verify(copy)
        self.assertEqual(copy, self.report)

    def test_contradictory_or_missing_receipts(self):
        for n, mutate in enumerate((
            lambda x: x['serial']['events'][0].update(hold=1),
            lambda x: x['serial']['events'][3].update(charged=0),
            lambda x: x['serial']['result']['actions'][1].update(applied=False),
            lambda x: x['serial']['events'].pop(10),
            lambda x: x['refusal']['events'].pop(),
            lambda x: x['batch'].update(final=x['serial']['final']),
        )):
            with self.subTest(n=n):
                saved = deepcopy(self.report)
                mutate(saved)
                with self.assertRaises(ValueError):
                    bridge.verify(saved)

    def test_model_claim_cannot_outlive_the_approved_version(self):
        for change in ('approval', 'append'):
            with self.subTest(change=change), TemporaryDirectory() as folder:
                root, rows = Path(folder), []
                path = root/'state'
                path.write_text('n=1\n')

                def approve(kind, permit, event):
                    if change == 'approval':
                        path.write_text('n=2\n')
                        # Mutating the callback argument cannot update the permit.
                        event['revision'] = runner.version(root)
                    return True

                def append(event):
                    rows.append(event)
                    if change == 'append' and event['op'] == 'claim':
                        path.write_text('n=2\n')
                    return True

                def transport(packet, turn):
                    self.fail('stale model request sent')

                book = ledger.Ledger('control', [bridge.SLOT], append)
                with self.assertRaisesRegex(ValueError, 'workspace changed'):
                    bridge.run(self.peer, root, bridge.TASK, 'M', bridge.CHECKS,
                               book=book, slot=bridge.SLOT, approve=approve,
                               authorize=bridge._authorize, transport=transport,
                               input_bound=lambda _: bridge.BOUND)
                self.assertEqual([event['op'] for event in rows], ['claim', 'cancel'])
                replay = ledger.Ledger('control', [bridge.SLOT], None, rows)
                for state in (book, replay):
                    self.assertTrue(state.stopped)
                    self.assertEqual(state.pending, rows[0]['approval'])
                    self.assertEqual((state.spent, state.held), (0, rows[0]['hold']))

    def test_failure_boundaries(self):
        for mode in ('default', 'storage', 'usage', 'transport', 'write', 'lost_receipt'):
            with self.subTest(mode=mode), TemporaryDirectory() as folder:
                root = Path(folder)
                path = root/'state'
                path.write_text('n=1\n')
                calls, rows = [], []

                def append(event):
                    if mode == 'storage':
                        return False
                    if mode == 'write' and event.get('kind') == 'action':
                        return False
                    if mode == 'lost_receipt' and event['op'] == 'receive' and path.read_text() == 'n=2\n':
                        raise OSError('unknown receipt')
                    rows.append(event)
                    return True

                book = ledger.Ledger('control', [bridge.SLOT], append)

                def transport(packet, turn):
                    self.assertIsNotNone(book.pending)
                    self.assertEqual(book.held, budget.quote(packet, bridge.BOUND))
                    calls.append(turn)
                    if mode == 'transport':
                        raise TimeoutError('unknown result')
                    reply = bridge._transport(packet, turn, False)
                    if mode == 'usage':
                        reply['usage'].pop('prompt_cache_hit_tokens')
                    return reply

                with self.assertRaises((OSError, ValueError)):
                    bridge.run(self.peer, root, bridge.TASK, 'M', bridge.CHECKS,
                               book=book, slot=bridge.SLOT, approve=lambda *_: True,
                               authorize=bridge._authorize, transport=transport,
                               input_bound=None if mode == 'default' else lambda _: bridge.BOUND)
                self.assertTrue(book.stopped)
                if mode in ('usage', 'transport'):
                    self.assertGreater(book.held, 0)
                self.assertEqual(calls, {'storage': [], 'default': [], 'usage': [0],
                                        'transport': [0]}.get(mode, [0, 1]))
                self.assertEqual(path.read_text(), 'n=2\n' if mode == 'lost_receipt' else 'n=1\n')
                if mode == 'lost_receipt':
                    replay = ledger.Ledger('control', [bridge.SLOT], None, rows)
                    self.assertTrue(replay.stopped)
                    self.assertIsNotNone(replay.pending)


if __name__ == '__main__':
    unittest.main()
