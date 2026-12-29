"""Test the desktop handshake with generated protocol records and no guest."""
from copy import deepcopy
import base64
from pathlib import Path
import tempfile
import unittest

import test_native_result as diag
import test_transport_control as inputs
import transport_session as session
from goal import control_evidence, test_native_feedback as feedback

v, wire = session.v, inputs.wire
TASK = b'public'
OUT = inputs.HEAD+'\n'
REV = 'c'*64


def initial(client):
    packet = inputs.initial(client)
    if client == 'mu':
        packet['messages'] = v.parse(feedback.body(task=TASK))['messages']
    else:
        packet['messages' if client == 'pi' else 'input'][-1]['content'][0]['text'] = TASK.decode()
    return packet


class TransportSession(unittest.TestCase):
    def measurement(self, control):
        proof = control.finish()
        policy = v.parse((control_evidence.meter.APPROVAL.parent/'manifest.json').read_bytes())['policy']
        control_evidence.measurement(control.client, policy, proof)
        for section, key, value in [('events', 'reserved', 1), ('exchanges', 'reply_sha256', 'b'*64),
                                    ('exchanges', 'id', 'R41-T1-Pi-1-1'), ('exchanges', 'wire_sha256', 'f'*64)]:
            changed = deepcopy(proof)
            changed[section][0][key] = value
            changed['meter_sha256'] = v.meter_digest(changed['events'])
            with self.assertRaises(ValueError):
                control_evidence.measurement(control.client, policy, changed)
        with self.assertRaises(ValueError):
            control_evidence.measurement(control.client, policy, dict(proof, synthetic=False))
        return proof['exchanges']

    def probe(self, client):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        control = session.fixture.Control(folder, client, inputs.HEAD)
        return session.Mu(control, TASK, True) if client == 'mu' else session.Cli(control, TASK)

    def test_mu_requires_correlated_confirmation_and_unchanged_tree(self):
        probe = self.probe('mu')
        packet = initial('mu')
        first = wire(packet)
        actions = []

        def request(raw):
            if raw == b'start':
                return b'native-1 1 open 70 393216 6\npublic'
            if raw == b'native-1 open 1 yes\n':
                return b'native-2 2 model %d\n' % len(first)+first
            if raw.startswith(b'native-2 model 2 model '):
                message = v.parse(raw.split(b'\n', 1)[1])['choices'][0]['message']
                packet['messages'].extend([message, feedback.feedback('call_0', output=OUT),
                                           feedback.feedback('call_1', 'denied', 'permission denied')])
                for i, call in enumerate(message['tool_calls'], 1):
                    args = call['function']['arguments'].encode()
                    actions.append(b'native-%d %d approve %d 1 %d 4 %d\nbash' % (i+2, i+2, i+1, i, len(args))+args)
                return actions.pop(0)
            if raw == b'native-3 execute 3 yes\n':
                return actions.pop(0)
            if raw == b'native-4 deny 4 no\n':
                second = wire(packet)
                return b'native-5 5 model %d\n' % len(second)+second
            self.assertIn(b'control-complete', raw)
            return b'closed'

        self.assertEqual(probe(request), (2, 1, 1))
        records = self.measurement(probe.control)
        stderr = (diag.SUB+diag.SESSION+diag.HOST.replace(b'request=3', b'request=4')+
                  b'DECISION 1 0 0 -\nOBS 2 1 1 0 41\nOBS 3 1 2 2 17\nDECISION 4 1 16 -\n'+
                  diag.END.replace(b'seq=4', b'seq=5').replace(b'denied=0', b'denied=1'))
        end = dict(counts=[2, 1, 1], returncode=0, stderr=base64.b64encode(stderr).decode(),
                   commands={'2': dict(mode='execute', status=0, bytes=41)},
                   changes={'2': dict(before_sha256=REV, after_sha256=REV)})
        altered = deepcopy(end)
        altered['changes']['2']['after_sha256'] = 'a'*64
        with self.assertRaises(ValueError):
            probe.finish(altered)
        review = probe.finish(end)
        self.assertEqual(review['result']['native']['state'], 'completed')
        control_evidence.mu(review, records, v.sha(TASK), True)
        review['records'][2]['intent']['arguments_sha256'] = 'a'*64
        with self.assertRaises(ValueError):
            control_evidence.mu(review, records, v.sha(TASK), True)

    def test_cli_matches_decisions_by_id_and_requires_command_effect(self):
        for client in ('pi', 'codex'):
            probe = self.probe(client)
            packet = initial(client)
            reply = probe.post(wire(packet), {})
            pi = client == 'pi'
            if pi:
                msg = v.parse(reply[6:].split(b'\n\n')[0])['choices'][0]['delta']
                packet['messages'].append(msg)
                calls = msg['tool_calls']
            else:
                calls = v.parse(reply.rsplit(b'event: response.completed\ndata: ', 1)[1])['response']['output']
                packet['input'].extend(calls)
            actions, observations = [], {}
            for i in ([0, 1] if pi else [1, 0]):
                key = 'call_'+str(i)
                text = 'permission denied' if i else OUT
                observations[key] = v.object_digest(text)
                if pi:
                    args = v.parse(calls[i]['function']['arguments'])
                    event = dict(type='tool_call', toolCallId=key, toolName='bash', input=args)
                    packet['messages'].append(dict(role='tool', tool_call_id=key, content=text))
                else:
                    args = v.parse(calls[i]['arguments'])
                    event = dict(hook_event_name='PreToolUse', cwd='/src', model='deepseek-flash',
                                 tool_name='Bash', tool_use_id=key, tool_input=dict(command=args['cmd']))
                    packet['input'].append(dict(type='function_call_output', call_id=key, output=text))
                mode = probe.vote(wire(event))
                self.assertEqual(mode, None if i else 'execute')
                effect = [None]*5 if i else [REV, REV, 0, 41, v.sha(OUT.encode())]
                fields = ([[] if i else ['exec'], bool(i), observations[key]] if pi
                          else ([None, None] if i else [1, 'd'*64]))
                actions.append([1, v.sha(wire(event)), 'bash' if pi else 'Bash', mode or 'deny', *fields, *effect])
            self.assertIn(b'control-complete', probe.post(wire(packet), observations))
            self.measurement(probe.control)
            end = dict(counts=[2, 1, 1], actions=actions, returncode=0, blocked=False, unobserved=0)
            self.assertEqual(probe.finish(end)['feedback'], observations)
            for row, field, change in [(0, 1, 'e'*64), (int(not pi), -1, 'f'*64), (int(pi), -2, 0)]:
                broken = deepcopy(end)
                broken['actions'][row][field] = change
                with self.assertRaises(ValueError):
                    probe.finish(broken)


if __name__ == '__main__':
    unittest.main()
