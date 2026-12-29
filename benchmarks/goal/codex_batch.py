"""Non-scoring D1 diagnostic. Fixed read-only proposals and synthetic replies only."""
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import diagnostic_driver as d, native_admission, native_evidence
from clients import cli_receipt, transport_control as fixture, transport_session

v = d.v
COMMANDS = (fixture.READ, 'git rev-parse --short=12 HEAD', 'echo ok; echo ok')


REASON = dict(type='reasoning', id='rs_fixture', status='completed', summary=[],
              content=[dict(type='reasoning_text', text='Read two revision identifiers.')],
              encrypted_content='synthetic-opaque')


class BatchControl(fixture.Control):
    def response(self, index, packet):
        v.require(self.client == 'codex', 'wrong fixture client')
        result = v.parse(fixture._reply(self.client, index == 0))
        if not index:
            result['output'] = [REASON, *fixture._calls(self.client, COMMANDS)]
        else:
            reason, = [x for x in packet['input'] if x['type'] == 'reasoning']
            v.require('encrypted_content' not in reason and reason['content'] == REASON['content']
                      and reason['summary'] == [], 'incomplete plaintext reasoning')
            rows = [item for item in packet['input'] if item['type'] == 'function_call_output']
            outputs = {item['call_id']: item['output'] for item in rows}
            v.require(len(rows) == 3 and set(outputs) == {'call_0', 'call_1', 'call_2'}
                      and outputs['call_0'].endswith(self.head+'\n')
                      and outputs['call_1'].endswith(self.head[:12]+'\n')
                      and 'permission denied' in outputs['call_2'] and self.head[:12] not in outputs['call_2'],
                      'missing concurrent result')
        return fixture.guest.compact(result).encode()


class Session(transport_session.Cli):
    counts = (2, 2, 1)

    def post(self, body, observations):
        if self.batch is not None:
            reason, = [x for x in v.parse(body)['input'] if x['type'] == 'reasoning']
            # The pre-repair adapter rejected this exact non-null field.
            v.require(reason['encrypted_content'] == REASON['encrypted_content']
                      and reason['content'] == REASON['content'] and not reason['summary'],
                      'changed reasoning fixture')
            self.conversion = dict(native_sha256=v.object_digest(reason),
                                   projected_sha256=v.object_digest({k: val for k, val in reason.items()
                                                                    if k != 'encrypted_content'}),
                                   fields=sorted(reason), plain_preserved=True, opaque_forwarded=False)
            print('Confirmed dual reasoning', flush=True)
        return super().post(body, observations)

    def vote(self, event):
        key, name, args, facts = self.batch.callback(event)
        i = facts['action']-1
        v.require(0 <= i < 3 and key == 'call_'+str(i)
                  and (name, v.parse(args)) == fixture.proposal('codex', COMMANDS[i])
                  and facts['scope'] == ('review' if i == 2 else 'execute'), 'changed synthetic proposal')
        mode = 'deny' if i == 2 else 'execute'
        self.actions.append((key, facts['callback_sha256'], mode))
        print('Fixed decision', i+1, mode, flush=True)
        return None if i == 2 else mode

    def finish(self, end):
        v.require(not cli_receipt.check('codex', end) and end['counts'] == [2, 2, 1]
                  and not end['returncode'] and not end['blocked'] and not end['unobserved'],
                  'unconfirmed Codex terminal')
        for action, fields in zip(self.actions, end['actions'], strict=True):
            key, callback, mode = action
            row = dict(zip(cli_receipt.codex_job.FIELDS, fields, strict=True))
            v.require(row['callback_sha256'] == callback and row['mode'] == mode and row['turn'] == 1
                      and row['name'] == 'Bash', 'different action')
            if mode == 'execute':
                raw = ((self.control.head if key == 'call_0' else self.control.head[:12])+'\n').encode()
                v.require(row['status'] == 0 and row['bytes'] == len(raw) and row['output_sha256'] == v.sha(raw)
                          and row['before_sha256'] == row['after_sha256'], 'different result')
        return dict(actions=self.actions, feedback=self.feedback, end=end, conversion=self.conversion)


def interrupted(private):
    """Require the closed saved-read interruption and separately billed format check."""
    plan, history = d.registered()
    _, _, checks, _, prior = v._review(d.ROOT)
    position = 'R41/T1/Codex'
    v.require(history == prior and prior[-3][:2] == (v.PROTOCOL, 1)
              and [(row[0], row[1], row[3]) for row in prior[-2:]] == [(position, 3, True), (position, 4, True)]
              and v.final_product(plan) == 'B',
              'unexpected batch phase')
    book = d.journal.Journal(private, plan)
    previous = d.load(d.ROOT, 'evidence/interrupted-t1-codex-4.json')
    v.require(book.closed_history() == history, 'unsettled charges')
    v.require(book.events(position, trial=4) == previous['events'] and book.status()['pending'] is None
              and v.object_digest(book.native_intents(position, trial=4)) == previous['intents_sha256'],
              'different interruption')
    print(v.canonical(book.status()))
    return plan, checks['R34/A/linux/grade_D1']


def admit(private, folder):
    v.require(folder.resolve(strict=True).parent == private.resolve(strict=True)
              and not folder.is_symlink(), 'wrong diagnostic directory')
    return interrupted(private)


def check_parallel_read(channel):
    """Interrupt all four initial tail handshakes of one synthetic reply before guest attachment."""
    from threading import Barrier, local
    from unittest.mock import patch
    endpoint = d.linked_host.endpoint
    state, ready = local(), Barrier(4, timeout=10)
    http, connect = endpoint._http, endpoint.connection
    failures = []

    def segment(host, context, maximum, body, headers=None, **kw):
        state.part = int(headers['X-Mu-Part']) if headers else 0
        return http(host, context, maximum, body, headers, **kw)

    def connection(*args):
        conn = connect(*args)
        if 3 <= state.part < 7 and state.part not in failures:
            def eof():
                failures.append(state.part)
                ready.wait()
                raise endpoint.ssl.SSLEOFError()
            conn.connect = eof
        return conn

    with patch.object(endpoint, '_http', side_effect=segment), patch.object(endpoint, 'connection', side_effect=connection):
        raw = channel.exchange(d.native_link.PROBE)
    v.require(raw == d.native_link.synthetic_flight() and sorted(failures) == [3, 4, 5, 6],
              'different parallel reply')
    return dict(parts=sorted(failures), size=len(raw), reply_sha256=v.sha(raw))


def check_saved_read(channel):
    """Lose one synthetic response and fail three GET handshakes. Never resubmit the POST."""
    from unittest.mock import patch
    endpoint = d.linked_host.endpoint
    receive, connect = endpoint._receive, endpoint.connection
    samples = []
    failed = posts = 0

    def interrupt(conn, maximum):
        part = receive(conn, maximum)
        samples.append(v.sha(part))
        if len(samples) == 1:
            raise TimeoutError('synthetic header loss')
        return part

    def connection(*args):
        nonlocal failed
        conn = connect(*args)
        if samples and failed < 3:
            def eof():
                nonlocal failed
                failed += 1
                raise endpoint.ssl.SSLEOFError()
            conn.connect = eof
        return conn

    def exchange(frame):
        nonlocal posts
        if posts or frame == b'begin':
            return channel.exchange(frame)
        # The inner handshake and begin have already completed. The next
        # request belongs only to the public, non-scoring D1 rehearsal.
        posts += 1
        with patch.object(endpoint, '_receive', side_effect=interrupt), \
                patch.object(endpoint, 'connection', side_effect=connection):
            answer = channel.exchange(frame)
        v.require(len(samples) >= 2 and samples[0] == samples[1] and failed == 3, 'unverified saved response')
        return answer

    from types import SimpleNamespace
    return SimpleNamespace(exchange=exchange, close=channel.close), samples


def run(private, folder):
    _, key = d.linked_host.endpoint.private(folder)
    try:
        plan, grader = admit(private, folder)
        ready, job = d.verified_endpoint(folder, 'D1', 'codex', plan, closed=False, version='B')
        from clients import hosted_job
        v.require(job.get('diagnostic') and job['before'] in hosted_job.BATCH_PROBES, 'not a batch diagnostic')
        d.save(folder, 'started.json', dict(run=ready['run'], head=job['head'], synthetic=True))
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            session = boot = flat = None

            def attach(raw):
                nonlocal session, boot, flat
                v.require(session is None, 'duplicate launch')
                boot, flat = native_admission.machine(d.ROOT, plan, raw, 'D1', 'Codex', grader, d.scope())
                d.save(folder, 'boot.json', boot)
                session = Session(BatchControl(Path(tmp), 'codex', boot['head']), boot['prompt'].encode())
                return session

            channel = d.linked_host.connection(folder, ready['run'])
            parallel = check_parallel_read(channel)
            probe, samples = check_saved_read(channel)
            counts, raw, proof = d.native_link.conversation(probe, attach)
            d.save(folder, 'checked.json', proof)
            receipt = v.parse(raw)
            d.save(folder, 'private.json', receipt)
            v.require(counts == (2, 2, 1) and v.canonical(receipt).encode() == raw, 'incomplete diagnostic')
            native_evidence._launch(plan, 'D1', 'Codex', flat, boot, receipt, grader)
            v.require(receipt['collection']['status'] == 'no_commit'
                      and receipt['independent']['rewards'] == grader['rows'][0]['rewards'], 'changed baseline')
            native_evidence._delivery(plan, 'D1', receipt['collection'], receipt['independent'], {}, grader)
            review = session.finish(receipt['end'])
            review['parallel_read'] = parallel
            review['saved_read'] = dict(discarded_sha256=samples[0], received_sha256=samples[1], injected_eofs=3)
            d.save(folder, 'control.json', dict(meter=session.control.finish(), review=review))
    finally:
        key.unlink(missing_ok=True)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == 'status':
        interrupted(Path(sys.argv[2]))
    else:
        run(*map(Path, sys.argv[1:]))
