"""Bind one measured first attempt to verified evidence and an existing private journal."""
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

    def stop(self):
        """Revoke release locally. Cleanup, unknown costs and final grading remain the caller's duty."""
        self._binding = None

    def exchange(self, body):
        """Return client bytes and hashes for one settled dispatch, or stop permanently."""
        binding, self._binding = self._binding, None
        if binding is None:
            raise meter.Stopped('closed attempt')
        # Two independently created bindings for the same position cannot each
        # spend the first request. The database rejects reuse before transmission.
        rid = self._position.replace('/', '-') + '-1-' + str(self._count+1)
        wire, receipt = binding.exchange(rid, body)
        events = self._book.events(self._position)
        if len(events) != self._count+1 or events[-1]['id'] != rid or receipt['id'] != rid:
            raise meter.Stopped('unmatched attempt receipt')
        self._count += 1
        self._binding = binding
        return wire, receipt
