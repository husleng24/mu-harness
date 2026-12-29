"""One desktop session after independent verification of the public guest, assignment and grader."""
import base64
import re
import time

from clients import native_channel, native_frames
from clients.attempt_capture import AttemptCapture
from . import attempt, journal, meter, native_feedback, native_scope, study_plan
from .journal import v


def now():
    return time.time_ns()//1_000_000


def deadline(policy, boot_ms, observed):
    """Never extend the guest deadline by time spent attaching to the runner."""
    current = now()
    checked = observed['checked_ms']
    v.require(v.integer(checked, 1) <= current and v.check_time(policy, checked, current)
              and boot_ms <= current, 'no current service review')
    terms = {k: observed[k] for k in ('model', 'rates', 'reserve_rates')}
    return study_plan.service_deadline(policy, boot_ms, current, **terms)


# The primary disclosure control is provenance. The authenticated, measured
# guest only contains the approved public input and its own task activity.
# Never include operator material in requests, votes or error messages.
_PRIVATE = re.compile(rb'-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:sk-|github_pat_|gh[pousr]_)[a-zA-Z0-9_-]{24,}')


class Admitted:
    """One metered attempt, after the desktop verifies the guest and task."""

    def __init__(self, root, private, run, position, plan, boot, launch, observed, key, *, grants, checkpoint=None, trial=1):
        self.trial = trial
        self.checkpoint = checkpoint
        self.position, self.boot_ms = position, boot['boot_ms']
        self.plan, self.observed = plan, observed
        policy = plan['policy']
        self.book = journal.Journal(private, plan)
        self.terms = meter.approval(policy)
        self.end = deadline(policy, self.boot_ms, observed)
        balance = self.book.status()
        v.require(not balance['pending'] and balance['remaining'] >= self.terms['hold_units']
                  and not self.book.events(position, trial=trial), 'insufficient or unresolved study account')
        self.task = boot['prompt'].encode()
        self.sent, self.confirmed, self.grants, self.commands = [], {}, [], {}
        self.ended = self.pending = self.prefix = None
        self.last_request = 0
        self._secret = key.encode()
        self.attempt = attempt.Attempt(root, private, position, launch, self._review,
                                       key=key, max_tokens=policy['max_tokens'], trial=trial)

    def _grant(self, position, protocol, rid, body, history):
        policy = self.plan['policy']
        grant = dict(trial=self.trial, plan_sha256=self.book.plan, body_sha256=v.sha(body), position=position, id=rid,
                     protocol=protocol, model=policy['model'], effort=policy['effort'], service=policy['service'],
                     authorized=True, isolated=True, grader_ready=True, price_current=True,
                     input_bound=self.terms['max_input'], deadline_ms=self.end)
        if self.checkpoint:
            self.checkpoint(self._visibility(grant, history))
        self.grants.append(grant.copy())
        return grant


class Session(Admitted):
    """One admitted μ attempt. Only the caller knows which authenticated run supplied boot.

    Construct only after native_admission.launch and hosted receipt checks.
    The native driver validates previous proposals and observations, the meter
    validates service, budget and settlement, and the desktop checks disclosure
    and each vote. A reply intent is distinct from observing the next boundary.
    """

    def __init__(self, root, private, run, position, plan, boot, launch, observed, key, *, grants, checkpoint=None, trial=1):
        super().__init__(root, private, run, position, plan, boot, launch, observed, key,
                         grants=grants, checkpoint=checkpoint, trial=trial)
        policy = plan['policy']
        self.scope = native_scope.Scope(run, position, self.task, grants=grants, deadline_ms=self.end)
        self.capture = AttemptCapture(self.task, requests=policy['max_requests'], max_tokens=policy['max_tokens'],
                                      extended=native_feedback.recent(plan, position))

    def _review(self, position, protocol, rid, body):
        # Attempt and MuChat have already checked exact prior feedback and native schema.
        policy = self.plan['policy']
        v.require(position == self.position and protocol == 'chat' and self.scope.votes[0]['mode'] == 'open'
                  and self.pending is None and self._secret not in body and not _PRIVATE.search(body)
                  and len(body) <= 262144 and self.end == deadline(policy, self.boot_ms, self.observed),
                  'unapproved disclosure')
        packet = v.parse(body)
        messages = packet['messages']
        tools = packet['tools']
        names = [tool['function']['name'] for tool in tools]
        v.require(len(set(names)) == len(names) and set(names) <= {
            'read_file', 'apply_edits', 'write_file', 'find_paths', 'search_text', 'bash', 'read_job', 'read_evidence'
        }, 'unregistered native tools')
        stable = v.object_digest([messages[:2], [t for t in tools if t['function']['name'] != 'read_evidence']])
        if self.prefix is None:
            self.prefix = stable
        v.require(self.prefix == stable, 'different task or tool instructions')
        self._observations(messages[2:])
        return self._grant(position, protocol, rid, body, messages[2:])

    def _visibility(self, grant, history):
        # Even when the response or final guest report is lost, a reviewed
        # request is evidence of what was available before dispatch. Only
        # the journal can establish actual dispatch and settlement.
        result = dict(grant=grant.copy(), visible=[], votes=[v.copy() for v in self.scope.votes
                                                             if v['model'] == self.last_request])
        if len(history) == 1 and history[0]['role'] == 'user':
            view = v.parse(history[0]['content'])
            result.update(first_record=view['first_record'], source_revision=view['source_revision'],
                          summary_sha256=v.sha(view['derived_summary'].encode()))
            records = [(row['request'], row) for row in view['records'] if row['kind'] == 'observation']
        else:
            records = [(n, v.parse(row['content'])) for n, row in enumerate(history, 1) if row['role'] == 'tool']
        result['visible'] = [dict(request=n, status=row['status'], output_sha256=v.sha(row['output'].encode()))
                             for n, row in records]
        return result

    def _observations(self, history):
        # Keep only ordinary command evidence for subsequent local retest review.
        # No raw commands, model texts or observations enter published reports.
        for command in self.commands.values():
            if 'observation' in command:
                continue
            if len(history) == 1 and history[0]['role'] == 'user':
                records = v.parse(history[0]['content'])['records']
                record, = [r for r in records if r['kind'] == 'observation' and r['request'] == command['request']]
            else:
                record = v.parse(history[command['request']-1]['content'])
            command['observation'] = dict(status=record['status'], output=record['output'])

    def _vote(self, seq, request, model, action, name, arguments):
        mode = self.scope(seq, request, model, action, name, arguments)
        if mode == b'execute':
            self.commands[request] = dict(request=request, proposal=arguments.decode())
        return mode

    def _record(self, intent):
        v.require(self.pending is None and now() < self.end, 'unresolved prior release')
        self.sent.append(intent)
        if intent['kind'] == 'authorization':
            self.pending = intent['request']
        else:
            self.last_request = intent['request']
        return True

    def __call__(self, request):
        binding, self.attempt = self.attempt, None
        v.require(binding is not None, 'session closed')

        def turn(frame):
            v.require(now() < self.end, 'expired release')
            raw = request(frame)
            if self.pending is not None:
                self.confirmed[self.pending] = now()
                self.pending = None
            return raw

        peer = native_frames.Desktop(turn, self._vote, capture=self.capture)
        try:
            counts = native_channel.supervise(binding, peer.turn, task=self.task, authorize=peer.authorize,
                                              record=self._record)
            v.require(peer.ended and peer.count == len(self.sent) and self.pending is None
                      and counts[0] == len(self.grants) > 0, 'unconfirmed native termination')
            self.ended = now()
            return counts
        finally:
            self.scope.close()
            binding.stop()
            self._secret = None

    def rows(self):
        rows = self.book.native_intents(self.position, trial=self.trial)
        current = [row for row in rows if row['stream'] == rows[-1]['stream']]
        v.require(self.ended and [row['intent'] for row in current] == self.sent, 'intent history mismatch')
        return current

    def finish(self, counts, raw):
        rows = self.rows()
        end = v.parse(raw)['end']
        v.require(list(counts) == end['counts'], 'different closure counts')
        return self.capture.finish(base64.b64decode(end['stderr'], validate=True), end['returncode'],
                                   counts, rows, position=self.position, stream=rows[0]['stream'], trial=self.trial,
                                   changes={int(k): row for k, row in end['changes'].items()})
