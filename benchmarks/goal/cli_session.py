"""Desktop driver for one admitted Pi or Codex trial. No execution or private task lookup."""
from clients import cli_frames
from clients.exchange import protocol_for
from . import native_session as common
from .journal import v


class Session(common.Admitted):
    """Use Attempt.serve_cli and the guest's normal HTTP transport. Never resume a lost vote."""

    def __init__(self, root, private, run, position, plan, boot, launch, observed, key, *, grants, checkpoint=None, trial=1):
        self.client = position.split('/')[-1].lower()
        v.require(self.client in ('pi', 'codex') and boot['name'] == self.client and position in v.ORDER
                  and type(grants) is frozenset, 'unregistered external client')
        super().__init__(root, private, run, position, plan, boot, launch, observed, key,
                         grants=grants, checkpoint=checkpoint, trial=trial)
        self.permissions, self.votes = grants, []
        self.observed_calls, self.keys = {}, {}

    def _vote(self, seq, key, name, args, scope):
        request = seq-1
        v.require(self.pending is None and common.now() < self.end
                  and request == len(self.votes)+len(self.grants), 'unexpected CLI request')
        if not self.votes:
            v.require((key, name, args, scope) == (None, 'open', self.task, 'open'), 'different CLI prompt')
        else:
            v.require(self.grants and key and key not in self.keys and scope in
                      ('read', 'write', 'execute', 'git', 'deny', 'review'), 'invalid CLI proposal')
            self.keys[key] = request
        required = {'read', scope}
        if scope in ('execute', 'git'):
            required.update(('write', 'execute'))
        allowed = scope not in ('review', 'deny') and required <= self.permissions
        mode = scope if allowed else 'deny'
        if mode == 'execute':
            self.commands[request] = dict(request=request, proposal=args.decode())
        self.votes.append(dict(seq=seq, request=request, turn=len(self.grants), mode=mode, human=False,
                               call_sha256=v.sha(key.encode()) if key else None, scope=scope,
                               name_sha256=v.sha(name.encode()), arguments_sha256=v.sha(args)))
        self.pending = request
        return allowed

    def _review(self, position, protocol, rid, body):
        # The Attempt has already matched the native task, prior batch and observations.
        v.require(position == self.position and protocol == protocol_for(self.client)
                  and self.votes and self.votes[0]['mode'] == 'open' and self.pending is None
                  and self._secret not in body and not common._PRIVATE.search(body)
                  and 0 < len(body) <= cli_frames.guest.BODY_BYTES
                  and self.end == common.deadline(self.plan['policy'], self.boot_ms, self.observed),
                  'unapproved CLI disclosure')
        packet = v.parse(body)
        tools = v.object_digest(packet['tools'])
        if self.prefix is None:
            self.prefix = tools
        v.require(self.prefix == tools, 'changed CLI tools')
        self._commands(packet)
        return self._grant(position, protocol, rid, body, self.observed_calls)

    def _commands(self, packet):
        # The latest results have already matched the guest digests. Keep
        # ordinary command output private for the operator's retest decision.
        pi = self.client == 'pi'
        remaining = {key: request for key, request in self.keys.items() if request in self.commands}
        field, kind = ('role', 'tool') if pi else ('type', 'function_call_output')
        for item in packet['messages' if pi else 'input']:
            if item.get(field) != kind:
                continue
            key = item['tool_call_id' if pi else 'call_id']
            if key in remaining:
                request = remaining.pop(key)
                output = item['content' if pi else 'output']
                v.require(v.object_digest(output) == self.observed_calls[str(request)], 'different CLI output')
                self.commands[request]['observation'] = output
        v.require(not remaining, 'missing command feedback')

    def _visibility(self, grant, history):
        return dict(grant=grant.copy(), votes=[row.copy() for row in self.votes if row['turn'] == len(self.grants)],
                    visible=history.copy(), tools_sha256=self.prefix)

    def __call__(self, request):
        binding, self.attempt = self.attempt, None
        v.require(binding is not None, 'session closed')

        def transfer(frame):
            v.require(common.now() < self.end, 'expired CLI release')
            acknowledged = None
            if self.pending is not None and frame != b'start':
                mode = self.votes[-1]['mode'].encode()
                v.require(frame.split(b' ', 1)[1] == mode, 'unmatched CLI vote frame')
                acknowledged = self.pending
            result = request(frame)
            if acknowledged is not None:
                self.confirmed[acknowledged] = common.now()
                self.pending = None
            return result

        def driver(post, vote):
            def exchange(body, observations):
                v.require(self.pending is None and set(self.keys) == set(observations),
                          'unconfirmed CLI proposal')
                self.observed_calls = {str(self.keys[key]): digest for key, digest in observations.items()}
                wire = post(body, observations)
                self.keys.clear()
                return wire
            return cli_frames.desktop(transfer, self.task, exchange, vote)

        try:
            counts = binding.serve_cli(driver, task=self.task, grants=self.permissions, authorize=self._vote)
            v.require(self.pending is None and counts[0] == len(self.grants) > 0
                      and len(self.confirmed) == len(self.votes) == 1+sum(counts[1:]), 'incomplete CLI stream')
            self.ended = common.now()
            return counts
        finally:
            binding.stop()
            self._secret = None

    def finish(self, counts, raw):
        from clients import cli_receipt
        rows = self.book.native_intents(self.position, trial=self.trial)
        stream = rows[-1]['stream']
        latest = [r for r in rows if r['stream'] == stream]
        end = v.parse(raw)['end']
        v.require(self.ended and end['counts'] == list(counts) and len(latest) == 1+sum(counts),
                  'CLI receipt does not match journal')
        cli_receipt.check(self.client, end)
        return dict(native=dict(stream=stream, client=self.client, tools_sha256=self.prefix),
                    end_sha256=v.object_digest(end))
