"""Non-scoring D1 diagnostic. Fixed read-only proposals and synthetic replies only."""
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import diagnostic_driver as d, native_admission, native_evidence
from clients import cli_receipt, transport_control as fixture, transport_session

v = d.v
COMMANDS = (fixture.READ, 'git rev-parse --short=12 HEAD', 'echo ok; echo ok')


class BatchControl(fixture.Control):
    def response(self, index, packet):
        v.require(self.client == 'codex', 'wrong fixture client')
        result = v.parse(fixture._reply(self.client, index == 0))
        if not index:
            result['output'] = list(fixture._calls(self.client, COMMANDS))
        else:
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
        return dict(actions=self.actions, feedback=self.feedback, end=end)


def interrupted(private):
    """Read the one open, fully billed attempt. Never open another one."""
    plan, history = d.registered()
    _, _, checks, _, prior = v._review(d.ROOT)
    v.require(history == prior and prior[-1][:2] == ('R41/T1/Pi', 1) and v.final_product(plan) == 'B',
              'unexpected batch phase')
    book = d.journal.Journal(private, plan)
    previous = d.load(d.ROOT, 'evidence/interrupted-t1-codex-1.json')
    v.require(book.events('R41/T1/Codex', trial=1) == previous['events'] and book.status()['pending'] is None
              and v.object_digest(book.native_intents('R41/T1/Codex', trial=1)) == previous['intents_sha256'],
              'different interruption')
    print(v.canonical(book.status()))
    return plan, checks['R34/A/linux/grade_D1']


def admit(private, folder):
    v.require(folder.resolve(strict=True).parent == private.resolve(strict=True)
              and not folder.is_symlink(), 'wrong diagnostic directory')
    return interrupted(private)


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
            counts, raw, proof = d.native_link.conversation(channel, attach)
            d.save(folder, 'checked.json', proof)
            receipt = v.parse(raw)
            d.save(folder, 'private.json', receipt)
            v.require(counts == (2, 2, 1) and v.canonical(receipt).encode() == raw, 'incomplete diagnostic')
            native_evidence._launch(plan, 'D1', 'Codex', flat, boot, receipt, grader)
            v.require(receipt['collection']['status'] == 'no_commit'
                      and receipt['independent']['rewards'] == grader['rows'][0]['rewards'], 'changed baseline')
            native_evidence._delivery(plan, 'D1', receipt['collection'], receipt['independent'], {}, grader)
            d.save(folder, 'control.json', dict(meter=session.control.finish(), review=session.finish(receipt['end'])))
    finally:
        key.unlink(missing_ok=True)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == 'status':
        interrupted(Path(sys.argv[2]))
    else:
        run(*map(Path, sys.argv[1:]))
