"""Bind one measured attempt to verified evidence and an existing private journal."""
from clients import attempt_wire
from clients.exchange import ClientExchange, protocol_for
from . import journal, meter, native_feedback, transport
from .journal import v

PLATFORM = ('max_tokens', 'accelerator', 'cpu', 'memory_bytes', 'network', 'scope_sha256', 'toolchain_sha256')


def close_reviewed(root, private):
    """After independent grading and evidence review, close the one matching position."""
    plan, history = v.reviewed_history(root)
    journal.Journal(private, plan).close_reviewed(history)


class Attempt:
    """Trusted caller only. No implicit approval, ledger initialization or restart.

    The caller must measure the actual launch from its own environment, supply
    the private study directory and review each immutable outbound request.
    The review callback implements Meter's preflight contract, including time,
    disclosure and isolation. This class never runs a project or grades a result.
    """

    def __init__(self, root, private, position, launch, review, *, key, max_tokens, trial=1):
        plan, prior = v.next_trial(root, position, launch, trial=trial)
        self._trial = trial
        _, task, version = position.split('/')
        policy = plan['policy']
        v.require(policy['accelerator'] == 'kvm' and callable(review)
                  and v.integer(max_tokens, 1) == policy.get('max_tokens')
                  and all(v.canonical(launch[k]) == v.canonical(policy[k]) for k in PLATFORM)
                  and all(launch[k] == plan['tasks'][task][k] for k in v.TASK_DIGESTS),
                  'different deployment or task inputs')
        self._book = journal.Journal(private, plan)
        v.require(self._book.closed_history() == prior, 'journal and reviewed history differ')
        client = version.lower() if version in ('Pi', 'Codex') else 'mu'
        self._stopped = False
        self._reply_deadline = None

        def preflight(*args):
            proof = review(*args)
            # Meter checks this grant before returning. The native intent
            # also has to commit before the same reply may leave the driver.
            self._reply_deadline = proof['deadline_ms']
            return proof

        gate = transport.deepseek_meter(self._book, position, protocol_for(client), preflight, key, trial=trial,
                                        revoked=lambda: self._stopped)
        self._binding = ClientExchange(client, gate, max_tokens=max_tokens)
        self._position = position
        self._extended = native_feedback.recent(plan, position)
        self._count = 0
        self._client = client
        self._prompt = plan['tasks'][task]['prompt_sha256']
        self._tokens = max_tokens

    def stop(self):
        """Revoke release locally. Cleanup, unknown costs and final grading remain the caller's duty."""
        self._stopped = True
        self._binding = None

    def exchange(self, body):
        """Return client bytes and hashes for one settled dispatch, or stop permanently."""
        binding, self._binding = self._binding, None
        if binding is None:
            raise meter.Stopped('closed attempt')
        result = self._post(binding, body)
        self._binding = binding
        return result

    def _post(self, binding, body):
        # Two independently created bindings for the same position cannot each
        # spend the first request. The database rejects reuse before transmission.
        rid = self._position.replace('/', '-') + f'-{self._trial}-' + str(self._count+1)
        wire, receipt = binding.exchange(rid, body)
        events = self._book.events(self._position, trial=self._trial)
        if len(events) != self._count+1 or events[-1]['id'] != rid or receipt['id'] != rid:
            raise meter.Stopped('unmatched attempt receipt')
        if self._stopped:
            raise meter.Stopped('revoked attempt')
        self._count += 1
        return wire, receipt

    def serve_submission(self, reader, writer, *, task, authorize, record):
        """Use one fresh native Submission channel. Never infer execution from a vote.

        The trusted supervisor owns the channel, endpoint identity, deadline,
        teardown and effects. It must review disclosure on every post and check
        current authority at each vote. record must accept a copy of each intent
        before the journal commits it and the client receives it. Rows describe
        intent to release, not acknowledgement. EOF closes local authority only.
        """
        binding, self._binding = self._binding, None
        if binding is None or self._count or self._client != 'mu' or self._stopped:
            raise meter.Stopped('unavailable native channel')
        v.require(type(task) is bytes and v.sha(task) == self._prompt and b'\0' not in task
                  and callable(authorize) and callable(record), 'unregistered submission')
        proposals, votes = [], {}
        previous, next_request = None, 1

        stream, sequence = None, 0

        def save(**facts):
            nonlocal stream, sequence
            intent = dict(position=self._position, **facts)
            v.require(not self._stopped and record(intent.copy()) is True
                      and not self._stopped, 'unconfirmed submission record')
            sequence += 1
            deadline = self._reply_deadline if intent['kind'] == 'model' else None
            stream = self._book.record_native(stream, sequence, intent, trial=self._trial, deadline_ms=deadline)
            v.require(not self._stopped, 'revoked submission')

        def vote(seq, request, model, action, name, arguments):
            if seq != 1:
                v.require(0 < action <= len(proposals) and model == next_request
                          and request == model+action, 'uncorrelated action')
                fn = proposals[action-1]['function']
                v.require(fn['name'].encode() == name and fn['arguments'].encode() == arguments,
                          'different native action')
            v.require(not self._stopped, 'revoked submission')
            decision = authorize(seq, request, model, action, name, arguments)
            v.require(type(decision) is bool, 'unconfirmed decision')
            save(kind='authorization', seq=seq, request=request, model=model, action=action,
                 name_sha256=v.sha(name), arguments_sha256=v.sha(arguments), allowed=decision)
            if seq != 1:
                votes[action] = decision
            return decision

        def post(body):
            nonlocal proposals, previous, next_request
            v.require(not self._stopped, 'revoked submission')
            native_feedback.check(body, task, previous, next_request if previous else 0, votes,
                                  extended=self._extended)
            if self._count:
                v.require(proposals, 'model request after terminal reply')
                next_request += 1+len(proposals)
            wire, receipt = self._post(binding, body)
            # Keep only the current batch for byte comparison. Native Chat
            # remains responsible for interpreting the model's response.
            previous = v.parse(wire)['choices'][0]['message']
            votes.clear()
            calls = previous.get('tool_calls')
            # Leave malformed or over-capacity replies intact for the native
            # adapter to classify. They cannot create an approval capability.
            proposals = calls if type(calls) is list and len(calls) <= 8 else []
            save(kind='model', request=next_request, **receipt)
            return wire

        try:
            return attempt_wire.serve(reader, writer, requests=self._book.policy['max_requests'],
                                      max_tokens=self._tokens, task=task, authorize=vote, exchange=post)
        finally:
            self.stop()
