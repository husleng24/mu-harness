"""Desktop side of the two-round control. Only fixed proposals and a synthetic meter."""
import base64
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import transport_control as fixture
import cli_receipt
from clients import attempt_wire, cli_frames, native_channel, native_frames
from clients.attempt_capture import AttemptCapture
from goal import cli_scope, native_scope
from goal.journal import v


def _mode(client, index, name, args, scope):
    v.require(index in (1, 2), 'unexpected control proposal')
    command = fixture.READ if index == 1 else fixture.REFUSE
    v.require((name, v.parse(args)) == fixture.proposal(client, command)
              and scope == ('execute' if index == 1 else 'git'), 'control proposal changed')
    return 'execute' if index == 1 else 'deny'


class Cli:
    counts = (2, 1, 1)

    def __init__(self, control, task):
        self.control, self.task = control, task
        self.client = control.client
        self.batch = None
        self.actions, self.feedback = [], {}

    def post(self, body, observations):
        if self.batch is None:
            v.require(not observations, 'unexpected observations')
            cli_scope.check_open(self.client, body, self.task)
        else:
            v.require(len(self.actions) == sum(self.counts[1:]), 'incomplete control votes')
            self.batch.check_feedback(body, observations)
            self.feedback = observations.copy()
        wire, receipt = self.control.exchange(body)
        self.batch = cli_scope.Batch(self.client, receipt['id'], body, wire, receipt)
        return wire

    def vote(self, event):
        v.require(self.batch is not None, 'missing control response')
        key, name, args, facts = self.batch.callback(event)
        mode = _mode(self.client, facts['action'], name, args, facts['scope'])
        v.require(key == 'call_'+str(facts['action']-1), 'different control call')
        self.actions.append((key, facts['callback_sha256'], mode))
        return mode if mode != 'deny' else None

    def __call__(self, request):
        counts = cli_frames.desktop(request, self.task, self.post, self.vote)
        v.require(counts == self.counts and self.batch.consumed, 'incomplete CLI control')
        return counts

    def finish(self, end):
        check_cli(self.client, self.control.head, self.actions, self.feedback, end)
        return dict(actions=self.actions, feedback=self.feedback, end=end)


def check_cli(client, head, actions, feedback, end):
    """Validate retained CLI control votes, observations and all measured effects."""
    v.require(len(actions) == 2 and set(feedback) == {'call_0', 'call_1'}
              and sorted((key, mode) for key, _, mode in actions) == [('call_0', 'execute'), ('call_1', 'deny')],
              'unmatched control decisions')
    for digest in feedback.values():
        v.fingerprint(digest)
    v.require(not cli_receipt.check(client, end) and end['counts'] == [2, 1, 1]
              and not end['returncode'] and not end['blocked'] and not end['unobserved'],
              'incomplete CLI receipt')
    pi = client == 'pi'
    columns = cli_receipt.pi_job.FIELDS if pi else cli_receipt.codex_job.FIELDS
    for expected, fields in zip(actions, end['actions'], strict=True):
        key, callback, mode = expected
        row = dict(zip(columns, fields, strict=True))
        v.require(row['turn'] == 1 and row['callback_sha256'] == callback and row['mode'] == mode
                  and row['name'] == ('bash' if pi else 'Bash'), 'wrong CLI decision')
        if pi:
            v.require(row['observed_sha256'] == feedback[key] and row['error'] == (mode == 'deny'),
                      'incorrect Pi result')
        if mode == 'execute':
            output = (head+'\n').encode()
            v.require(row['before_sha256'] == row['after_sha256'] and row['status'] == 0
                      and row['bytes'] == len(output) and row['output_sha256'] == v.sha(output),
                      'unexpected command effect')


class Mu:
    def __init__(self, control, task, extended):
        self.control, self.task = control, task
        self.capture = AttemptCapture(task, requests=70, max_tokens=393216, extended=extended)
        self.records = []

    def review(self, seq, request, model, action, name, args):
        if seq == 1:
            v.require((request, model, action, name, args) == (0, 0, 0, b'open', self.task), 'wrong control task')
            return b'open'
        v.require(model == 1 and seq == action+2 and request == action+1, 'wrong control action')
        return _mode('mu', action, name.decode(), args, native_scope.classify(name, args)).encode()

    def record(self, facts):
        self.records.append(dict(stream=1, sequence=len(self.records)+1, at_ms=time.time_ns()//1_000_000,
                                 intent=dict(position=self.control.position, **facts)))

    def serve_submission(self, reader, writer, *, task, authorize, record):
        def post(body):
            wire, receipt = self.control.exchange(body)
            record(dict(kind='model', request=len(self.records), **receipt))
            return wire

        def vote(seq, request, model, action, name, args):
            allowed = authorize(seq, request, model, action, name, args)
            record(dict(kind='authorization', seq=seq, request=request, model=model, action=action,
                        name_sha256=v.sha(name), arguments_sha256=v.sha(args), allowed=allowed))
            return allowed

        return attempt_wire.serve(reader, writer, task=task, requests=70, max_tokens=393216,
                                  exchange=post, authorize=vote)

    def __call__(self, request):
        peer = native_frames.Desktop(request, self.review, capture=self.capture)
        counts = native_channel.supervise(self, peer.turn, task=self.task, authorize=peer.authorize, record=self.record)
        v.require(peer.ended and peer.count == len(self.records) == 5 and counts == (2, 1, 1), 'incomplete μ control')
        return counts

    def finish(self, end):
        v.require(end['counts'] == [2, 1, 1] and end['returncode'] == 0
                  and end['commands'] == {'2': dict(mode='execute', status=0, bytes=41)}
                  and set(end['changes']) == {'2'}, 'wrong μ command')
        change = end['changes']['2']
        v.require(change['before_sha256'] == change['after_sha256'], 'unexpected μ mutation')
        result = self.capture.finish(base64.b64decode(end['stderr'], validate=True), end['returncode'],
                                     tuple(end['counts']), self.records, position=self.control.position,
                                     stream=1, changes={2: change})
        native = result['native']
        v.require(native['state'] == 'completed' and not native['unknown_effects']
                  and native['observations'] == dict(ok=1, error=0, denied=1), 'incomplete μ receipt')
        return dict(records=self.records, result=result, end=end)
