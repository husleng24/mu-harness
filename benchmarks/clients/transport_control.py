"""Two metered offline replies to an actual client. No model transport or account."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guest
import ledger
from clients.exchange import ClientExchange, protocol_for
from goal import journal, meter
from goal.journal import v

READ = 'git rev-parse HEAD'
REFUSE = 'git add README.md'
VERSIONS = {'mu': 'F', 'pi': 'Pi', 'codex': 'Codex'}


def proposal(client, command):
    if client == 'codex':
        return 'exec_command', dict(cmd=command)
    args = dict(command=command)
    if client == 'mu':
        args['cwd'] = '.'
    return 'bash', args


def _calls(client, commands=(READ, REFUSE)):
    for i, command in enumerate(commands):
        name, args = proposal(client, command)
        key = 'call_'+str(i)
        if client == 'codex':
            yield dict(type='function_call', id='fc_'+str(i), call_id=key, name=name,
                       status='completed', arguments=guest.compact(args))
        else:
            yield dict(type='function', id=key, function=dict(name=name, arguments=guest.compact(args)))


def _reply(client, first):
    if client == 'codex':
        result = v.parse(guest.responses_reply('exec_command' if first else None))
        if first:
            result['output'] = list(_calls(client))
    else:
        result = v.parse(guest.chat_reply('bash' if first else None, client))
        if first:
            result['choices'][0]['message']['tool_calls'] = list(_calls(client))
    return guest.compact(result).encode()


def _feedback(packet, client, head):
    if client == 'codex':
        pairs = [(item['call_id'], item['output']) for item in packet['input']
                 if item['type'] == 'function_call_output']
    else:
        pairs = [(item['tool_call_id'], item['content']) for item in packet['messages'] if item['role'] == 'tool']
    values = dict(pairs)
    v.require(len(pairs) == 2 and set(values) == {'call_0', 'call_1'}
              and all(type(value) is str for value in values.values())
              and head in values['call_0'] and head not in values['call_1']
              and 'permission denied' in values['call_1'], 'missing actual feedback')


class Control:
    """Only for the non-scoring transport control.

    The caller supplies an empty private temporary folder, checks the client
    identity and votes, and independently verifies exit, unchanged project,
    denied staging and guest teardown. No live journal may be supplied.
    """
    def __init__(self, folder, client, head):
        v.require(client in VERSIONS, 'unknown control client')
        v.fingerprint(head, 40)
        self.client, self.head = client, head
        self.position = 'R41/'+VERSIONS[client]+'/linux/transport'
        self.sim = ledger.Simulation(folder, None, requests=2)
        self.book = self.sim.book
        gate = meter.Meter(self.book, self.position, protocol_for(client), self.sim._fixture, self._send)
        self.channel = ClientExchange(client, gate, max_tokens=self.sim.terms['max_output'])

    def _send(self, protocol, raw, deadline):
        index = len(self.sim.receipts)
        state = self.book.status()
        v.require(index < 2 and state['pending'] == self.key and state['reserved'] == self.sim.terms['hold_units']
                  and protocol == protocol_for(self.client) and deadline == self.sim.deadline
                  and self.sim.digest == v.sha(raw), 'unconfirmed synthetic hold')
        return 200, self.response(index, v.parse(raw))

    def response(self, index, packet):
        if index:
            _feedback(packet, self.client, self.head)
        return _reply(self.client, index == 0)

    def exchange(self, body):
        self.key = self.position.replace('/', '-')+'-1-'+str(len(self.sim.receipts)+1)
        wire, receipt = self.channel.exchange(self.key, body)
        self.sim.receipts.append(receipt)
        return wire, receipt

    def finish(self):
        book = journal.Journal(self.sim.folder, self.sim.plan)
        events = book.events(self.position)
        state = book.status()
        v.require(len(events) == len(self.sim.receipts) == 2 and state['pending'] is None and not state['reserved']
                  and [e['id'] for e in events] == [r['id'] for r in self.sim.receipts]
                  and v.account(events, book.policy, dict(units=0, requests=set())) == state['charged'],
                  'incomplete synthetic ledger')
        # Use a fresh request ID and the same full hold. A third reservation
        # must fail specifically on this temporary two-request ceiling.
        terms = self.sim.terms
        v.require(state['charged']+terms['hold_units'] <= book.policy['trial_units'], 'cost would mask request limit')
        try:
            book.reserve(self.position, 'control-extra', terms['max_input'], terms['max_output'])
        except ValueError as error:
            v.require(str(error) == 'attempt budget' and book.status() == state and book.events(self.position) == events,
                      'unexpected budget rejection')
        else:
            raise ValueError('missing budget rejection')
        return dict(synthetic=True, external_inference=False, requests=2, pending=0, excess_refused=True,
                    simulated_units=state['charged'], events=events, exchanges=self.sim.receipts,
                    meter_sha256=v.meter_digest(events))
