"""Synthetic requests through the native meters and a separate temporary journal."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import meter
from goal.test_cli_request import pi, codex
from goal.test_mu_chat import request as mu
import transport_control as probe

HEAD = 'abcdef0123'*4


def wire(value):
    return json.dumps(value, separators=(',', ':')).encode()


def initial(name):
    if name == 'mu':
        packet = mu()
        packet['max_tokens'] = 393216
        packet['tools'][0]['function']['name'] = 'bash'
    elif name == 'pi':
        packet = pi()
        packet['max_completion_tokens'] = 393216
    else:
        packet = codex()
    return packet


class Transport(unittest.TestCase):
    def new(self, name):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        return probe.Control(folder, name, HEAD)

    def first(self, name):
        control = self.new(name)
        packet = initial(name)
        raw, receipt = control.exchange(wire(packet))
        self.assertIn(b'git rev-parse HEAD', raw)
        self.assertIn(b'git add README.md', raw)
        self.assertNotIn(HEAD.encode(), raw)
        self.assertEqual(receipt['protocol'], 'responses' if name == 'codex' else 'chat')
        if name == 'codex':
            calls = json.loads(raw.rsplit(b'event: response.completed\ndata: ', 1)[1])['response']['output']
            packet['input'].extend(calls)
            packet['input'].extend(dict(type='function_call_output', call_id=c['call_id'], output=text)
                                   for c, text in zip(calls, [HEAD+'\n', 'permission denied'], strict=True))
        else:
            first = json.loads(raw.split(b'\n\n')[0][6:] if name == 'pi' else raw)['choices'][0]
            message = first.get('delta') or first['message']
            packet['messages'].append(message)
            packet['messages'].extend(dict(role='tool', tool_call_id=c['id'], content=text)
                                      for c, text in zip(message['tool_calls'], [HEAD+'\n', 'permission denied'],
                                                         strict=True))
        return control, packet

    def test_all_clients_share_one_budget_and_feedback_test(self):
        for name in ('mu', 'pi', 'codex'):
            with self.subTest(client=name):
                control, packet = self.first(name)
                done, _ = control.exchange(wire(packet))
                self.assertIn(b'control-complete', done)
                proof = control.finish()
                self.assertEqual(proof['requests'], 2)
                self.assertEqual(proof['pending'], 0)
                self.assertTrue(proof['excess_refused'])
                self.assertTrue(proof['synthetic'])
                self.assertFalse(proof['external_inference'])
                self.assertNotIn(HEAD, json.dumps(proof))

    def test_concurrent_control_requires_all_three_distinct_results(self):
        from goal.codex_batch import BatchControl, REASON
        for omission in (None, 0, 1, 2):
            with self.subTest(omission=omission):
                folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
                control = BatchControl(folder, 'codex', HEAD)
                packet = initial('codex')
                raw, _ = control.exchange(wire(packet))
                calls = json.loads(raw.rsplit(b'event: response.completed\ndata: ', 1)[1])['response']['output']
                reason, *calls = calls
                self.assertEqual(reason, REASON)
                self.assertEqual([c['type'] for c in calls], ['function_call']*3)
                packet['input'].extend([reason, *calls])
                answers = [HEAD+'\n', HEAD[:12]+'\n', 'permission denied']
                packet['input'].extend(dict(type='function_call_output', call_id=calls[i]['call_id'], output=answers[i])
                                       for i in (0, 2, 1) if i != omission)
                if omission is None:
                    control.exchange(wire(packet))
                    self.assertTrue(control.finish()['synthetic'])
                else:
                    with self.assertRaisesRegex(meter.Stopped, 'exchange stopped at transport'):
                        control.exchange(wire(packet))

    def test_missing_output_or_interchanged_call_ids_cannot_complete(self):
        for name in ('mu', 'pi', 'codex'):
            for swap in (False, True):
                with self.subTest(client=name, swap=swap):
                    control, packet = self.first(name)
                    if swap:
                        changed = json.loads(wire(packet))
                        a, b = changed['input' if name == 'codex' else 'messages'][-2:]
                        key = 'call_id' if name == 'codex' else 'tool_call_id'
                        a[key], b[key] = b[key], a[key]
                        raw = wire(changed)
                    else:
                        raw = wire(packet).replace(HEAD.encode(), b'wrong')
                    with self.assertRaises(meter.Stopped):
                        control.exchange(raw)
                    with self.assertRaises((ValueError, meter.Stopped)):
                        control.exchange(wire(packet))
                    with self.assertRaises(ValueError):
                        control.finish()

    def test_no_fixture_output_cap_or_unsupported_entry(self):
        with self.assertRaises(ValueError):
            self.new('other')
        control = self.new('pi')
        with self.assertRaises(meter.Stopped):
            control.exchange(wire(pi()))
        self.assertFalse(control.book.status()['pending'])


if __name__ == '__main__':
    unittest.main()
