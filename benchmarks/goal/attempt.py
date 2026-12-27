"""Bind one measured first attempt to verified evidence and an existing private journal."""
from clients import attempt_wire
from clients.exchange import ClientExchange, protocol_for
from . import journal, meter, transport
from .journal import v

PLATFORM = ('accelerator', 'cpu', 'memory_bytes', 'network', 'scope_sha256', 'toolchain_sha256')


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

    def __init__(self, root, private, position, launch, review, *, key, max_tokens):
        plan, prior = v.next_trial(root, position, launch)
        _, task, version = position.split('/')
        policy = plan['policy']
        v.require(policy['accelerator'] == 'kvm' and callable(review)
                  and all(v.canonical(launch[k]) == v.canonical(policy[k]) for k in PLATFORM)
                  and all(launch[k] == plan['tasks'][task][k] for k in v.TASK_DIGESTS),
                  'different deployment or task inputs')
        self._book = journal.Journal(private, plan)
        v.require(self._book.closed_history() == prior, 'journal and reviewed history differ')
        client = version.lower() if version in ('Pi', 'Codex') else 'mu'
        gate = transport.deepseek_meter(self._book, position, protocol_for(client), review, key)
        self._binding = ClientExchange(client, gate, max_tokens=max_tokens)
        self._position = position
        self._count = 0
        self._client = client
        self._prompt = plan['tasks'][task]['prompt_sha256']
        self._tokens = max_tokens
        self._stopped = False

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
        rid = self._position.replace('/', '-') + '-1-' + str(self._count+1)
        wire, receipt = binding.exchange(rid, body)
        events = self._book.events(self._position)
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
        current authority at each vote. record must confirm durable recording
        before a decision or settled reply is released. Its rows describe
        intent to release, not acknowledgement. EOF closes local authority only.
        """
        binding, self._binding = self._binding, None
        if binding is None or self._count or self._client != 'mu' or self._stopped:
            raise meter.Stopped('unavailable native channel')
        v.require(type(task) is bytes and v.sha(task) == self._prompt and b'\0' not in task
                  and callable(authorize) and callable(record), 'unregistered submission')
        proposals = []
        next_request = 1

        def save(**facts):
            v.require(not self._stopped and record(dict(position=self._position, **facts)) is True
                      and not self._stopped, 'unconfirmed submission record')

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
            return decision

        def post(body):
            nonlocal proposals, next_request
            v.require(not self._stopped, 'revoked submission')
            if not self._count:
                messages = v.parse(body)['messages']
                v.require(len(messages) == 2 and [m['role'] for m in messages] == ['system', 'user']
                          and v.parse(messages[1]['content'])['task'].encode() == task, 'different native task')
            else:
                v.require(proposals, 'model request after terminal reply')
                next_request += 1+len(proposals)
            wire, receipt = self._post(binding, body)
            # Keep only the current batch for byte comparison. Native Chat
            # remains responsible for interpreting the model's response.
            message = v.parse(wire)['choices'][0]['message']
            proposals = message.get('tool_calls') or []
            v.require(type(proposals) is list and len(proposals) <= 8, 'invalid native batch')
            save(kind='model', request=next_request, **receipt)
            return wire

        try:
            return attempt_wire.serve(reader, writer, requests=self._book.policy['max_requests'],
                                      max_tokens=self._tokens, task=task, authorize=vote, exchange=post)
        finally:
            self.stop()
