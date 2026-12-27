"""Read-only synthetic D1/C rehearsal on an admitted job. No live account or journal."""
import base64
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import diagnostic_driver as d, native_feedback
from clients import attempt_wire, edit_fixture, native_channel, native_desktop, native_frames
from clients.attempt_capture import AttemptCapture

v = d.v
POSITION = 'R40/D1/C'
WIDTHS = (1, 1, 1, 2, 4, 4, 3)
DENIED = {2, 8, 9, 17, 18, 19, 21}
WINDOWS = [None, None, None, [4, 10], [7, 15], [10, 24], [15, 33], [15, 40]]


class Probe:
    """Match the batch widths and rejection positions using only fixed reads of public data."""

    def __init__(self, task):
        self.task = task
        self.capture = AttemptCapture(task, requests=70, max_tokens=393216, extended=True)
        self.records, self.windows = [], []
        self.previous, self.model, self.votes = None, 0, {}
        self.expected = [(1, 0, 0, 0, b'open', task)]

    def review(self, *fields):
        v.require(self.expected and self.expected.pop(0) == fields, 'unexpected proposal')
        if fields[1] in DENIED:
            return b'deny'
        return b'open' if fields[0] == 1 else b'approve'

    def record(self, intent):
        self.records.append(dict(stream=1, sequence=len(self.records)+1, at_ms=time.time_ns()//1_000_000,
                                 intent=dict(position=POSITION, **intent)))
        return True

    def serve_submission(self, reader, writer, *, task, authorize, record):
        def vote(seq, request, model, action, name, args):
            allowed = authorize(seq, request, model, action, name, args)
            if action:
                self.votes[action] = allowed
            record(dict(kind='authorization', seq=seq, request=request, model=model, action=action,
                        name_sha256=v.sha(name), arguments_sha256=v.sha(args), allowed=allowed))
            return allowed

        def exchange(body):
            turn = len(self.windows)
            v.require(not self.expected and turn <= len(WIDTHS), 'unexpected batch')
            native_feedback.check(body, task, self.previous, self.model, self.votes, extended=True)
            messages = v.parse(body)['messages']
            window = None
            if messages[-1]['role'] == 'user' and len(messages) == 3:
                view = v.parse(messages[-1]['content'])
                window = [view['first_record'], view['source_revision']]
            self.windows.append(window)
            v.require(window == WINDOWS[turn], 'unexpected window')
            self.model += 1+len(self.votes)
            self.votes.clear()
            message = dict(role='assistant', content='Done')
            if turn < len(WIDTHS):
                calls = []
                for i in range(1, WIDTHS[turn]+1):
                    args = dict(path='httpx/_models.py', offset=0, length=4096 if turn == 4 else 32)
                    call, = edit_fixture._call(f't{turn}a{i}', 'read_file', args)['tool_calls']
                    calls.append(call)
                    self.expected.append((len(self.records)+1+i, self.model+i, self.model, i,
                                          b'read_file', call['function']['arguments'].encode()))
                message.update(content=None, tool_calls=calls)
            self.previous = message
            wire = edit_fixture._reply(turn+1, message)
            record(dict(kind='model', request=self.model, id=f'R40-D1-C-1-{turn+1}', protocol='chat',
                        client_sha256=v.sha(body), request_sha256=v.sha(body),
                        reply_sha256=v.sha(wire), wire_sha256=v.sha(wire)))
            return wire

        return attempt_wire.serve(reader, writer, requests=70, max_tokens=393216, task=task,
                                  authorize=vote, exchange=exchange)

    def __call__(self, request):
        peer = native_frames.Desktop(request, self.review, capture=self.capture)
        counts = native_channel.supervise(self, peer.turn, task=self.task, authorize=peer.authorize, record=self.record)
        v.require(peer.ended and peer.count == len(self.records) == 25 and counts == (8, 9, 7)
                  and self.windows == WINDOWS, 'incomplete synthetic session')
        return counts


def rehearse(folder):
    _, secret = d.linked_host.endpoint.private(folder)
    try:
        plan, _ = d.registered()
        ready, _ = d.deployment(folder, POSITION, plan, closed=False)
        _, prior = d.native_admission._inputs(d.ROOT, plan, 'C')
        identity = d.load(d.ROOT, 'evidence/a-d1-kvm-2.json')['details']['grade_D1']['identity']
        launch = practice = None

        def admit(raw):
            nonlocal launch, practice
            v.require(launch is None, 'duplicate launch')
            launch = native_desktop.verify_launch(raw, 'D1', 'C', plan, prior, identity)
            practice = Probe(launch['prompt'].encode())
            return practice

        channel = d.linked_host.connection(folder, ready['run'])
        counts, raw, proof = d.native_link.conversation(channel, admit)
        d.save(folder, 'checked.json', proof)
        receipt = v.parse(raw)
        end, grade = receipt['end'], receipt['independent']
        v.require(receipt['launch_sha256'] == v.object_digest(launch) and receipt['unmounted'] is True
                  and receipt['guest']['guest_exit'] == receipt['guest']['final_populated'] == 0
                  and end['counts'] == list(counts) and not end['commands'] and not end['changes']
                  and receipt['collection'] == dict(status='no_commit', tip=identity['head'], base=identity['head'],
                      tree=identity['tree'], patch_sha256='', bundle_sha256='')
                  and all(grade[k] == launch['facts'][k] for k in ('input_sha256', 'verifier_sha256'))
                  and grade['task'] == 'D1' and grade['delivery'] == 'none' and grade['accelerator'] == 'kvm'
                  and grade['guest_exit'] == 0 and grade['rewards'] == dict(reward=0, p2p_passed=1404,
                      p2p_total=1404, f2p_passed=0, f2p_total=108), 'unexpected measurement')
        result = practice.capture.finish(base64.b64decode(end['stderr'], validate=True), end['returncode'],
                                         counts, practice.records, position=POSITION, stream=1)
        native = result['native']
        v.require(native['state'] == 'completed' and not native['unknown_effects'] and
                  native['observations'] == dict(ok=9, error=0, denied=7), 'unexpected terminal')
        d.save(folder, 'review.json', dict(synthetic=True, state=native['state'], model_requests=0, unmounted=True,
                  windows=practice.windows, counts=list(counts), rewards=grade['rewards'], result_sha256=v.sha(raw),
                  binary_sha256=launch['binary_sha256'], review_sha256=v.object_digest(result),
                  desktop_sha256=v.sha(Path(__file__).read_bytes())))
    finally:
        secret.unlink(missing_ok=True)


if __name__ == '__main__':
    rehearse(Path(sys.argv[1]))
