"""Bind local guest shutdown and the desktop journal to one registered dispatch."""
from hashlib import sha256
import secrets

from verify_goal import fingerprint, integer, parse, require
from . import cases, link


class Console(link.Session):
    """Keep the existing one-shot call, sequence, size and vote checks on a local pipe."""

    def __init__(self, admit, exchange, authorize, export):
        def ask(frame):
            kind, data = frame.split(b' ', 1)
            if kind == b'launch':
                return link._decision(admit(data))
            if kind == b'model':
                seq, body = data.split(b' ', 1)
                reply = exchange(int(seq), body)
                require(type(reply) is bytes, 'unconfirmed model reply')
                return reply
            require(kind == b'vote', 'invalid local operation')
            vote = parse(data)
            return link._decision(authorize(vote['item'], vote['digest']))

        super().__init__('trial', ask)
        self._export = export

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self._close()
        else:
            self._state = 'closed'

    def export(self, diff):
        # The local peer already has the complete bytes. No network chunks
        # or acknowledgement traffic are needed to review an export.
        with self._once('running', 'exported'):
            require(self._models and type(diff) is bytes and 0 < len(diff) <= link.DIFF,
                    'invalid local export')
            return link._decision(self._export(diff)) == b'yes'


def select(policy, deployment):
    """The caller supplies a measured deployment only for an explicitly local plan."""
    expected = policy.get('local')
    if deployment is None:
        require('local' not in policy, 'missing local deployment')
        return None
    from . import local_platform
    require(type(deployment) is local_platform.Deployment and deployment.local is not None
            and expected == deployment.binding(), 'unregistered local deployment')
    return expected


def _launch(intent, local, nonce):
    fingerprint(nonce)
    return dict(run='local-'+cases._digest([intent, local, nonce]), nonce=nonce, local=local)


def launch(intent, local):
    return _launch(intent, local, secrets.token_hex(32))


def proof(runner, client_end, grading, receipt, journal_sha256):
    """Record only after trial() and grade() both returned from their cleanup paths."""
    return dict(run=runner['run'], client_poweroff_ms=client_end, grader_poweroff_ms=receipt['ended_ms'],
                transcript_sha256=cases._digest([runner, client_end, grading, receipt, journal_sha256]))


def check(folder, closure, *, journal_sha256=None):
    """Recompute both boundaries without needing the temporary emulator or any account."""
    c = closure
    runner, desktop = c['runner'], c['desktop']
    local = runner['local']
    require(set(local) == {'commit', 'platform_sha256', 'grant_sha256'}, 'invalid local scope')
    fingerprint(local['commit'], 40)
    fingerprint(local['platform_sha256'])
    fingerprint(local['grant_sha256'])
    intent = {k: c[k] for k in ('position', 'trial', 'plan_sha256', 'job_sha256', 'executor_sha256', 'started_ms')}
    require(runner == _launch(intent, local, runner['nonce']), 'changed local launch')
    client_end = integer(desktop['client_poweroff_ms'], integer(c['started_ms'], 1))
    integer(c['ended_ms'], client_end)
    grading = {k: c[k] for k in ('client_sha256', 'bundle_sha256')}
    receipt = {k: c[k] for k in ('grade_sha256', 'ended_ms', 'identity')}
    for name, data in (('intent', intent), ('runner', runner), ('grading', grading),
                       ('received', dict(receipt, desktop=desktop))):
        require(cases._read_bytes(folder/(name+'.json'), cases.SEAL_LIMIT) == cases._encode(data),
                'changed local metadata')
    if journal_sha256 is None:
        journal_sha256 = sha256(cases._read_bytes(folder/'events.jsonl', (70*8+2)*link.BLOCK)).hexdigest()
    journal = sha256()
    for row in c['records']:
        journal.update(cases._encode(row)+b'\n')
    require(journal.hexdigest() == journal_sha256, 'changed local journal')
    expected = proof(runner, client_end, grading, receipt, journal.hexdigest())
    require(cases._encode(expected) == cases._encode(desktop), 'unmatched local transcript')
