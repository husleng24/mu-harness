"""Bind one client attempt to its trusted meter. No transport, guest or fixture policy."""
from goal import cli_request, meter, streaming
from goal.journal import v
from goal.mu_chat import MuChat


def protocol_for(client):
    """Select the upstream protocol independently of any client-supplied fields."""
    v.require(client in ('mu', 'pi', 'codex'), 'unknown client')
    return 'responses' if client == 'codex' else 'chat'


class ClientExchange:
    """Use one binding exclusively and serially for one attempt.

    The driver supplies a fresh Meter for the registered position, including
    authorization, isolation checks, metering and transport callbacks. It owns
    request IDs, deadlines, terminal evidence and all guest communication.
    """

    def __init__(self, client, gate, *, max_tokens):
        self._protocol = protocol_for(client)
        v.require(isinstance(gate, meter.Meter) and not gate.closed and gate.protocol == self._protocol,
                  'open matching meter required')
        terms = meter.approval(gate.book.policy)
        v.require(v.integer(max_tokens, 1) <= terms['max_output'], 'invalid client selection')
        self._client = client
        self._limit = max_tokens
        self._channel = (MuChat(gate, model=terms['api_model'], max_tokens=max_tokens)
                         if client == 'mu' else gate)

    def exchange(self, request_id, body):
        """Return (native reply bytes, digest receipt) only after settlement.

        Supply one unframed request and a unique driver-assigned ID. Any failure
        closes this binding. Inspect the journal even if no receipt was returned.
        """
        channel, self._channel = self._channel, None
        if channel is None:
            raise meter.Stopped('client exchange closed')
        # Both input conversion before reservation and SSE rendering after
        # settlement can fail while the underlying meter itself is still open.
        stage = 'request'
        try:
            v.label(request_id)
            native = self._client == 'mu'
            upstream = body if native else cli_request.upstream(self._client, body, max_tokens=self._limit)
            reply = channel.exchange(request_id, upstream)
            stage = 'stream'
            wire = reply if native else streaming.frames(self._protocol, reply)
        except ValueError:
            raise meter.Stopped('invalid client '+stage) from None
        receipt = dict(id=request_id, protocol=self._protocol, client_sha256=v.sha(body),
                       request_sha256=v.sha(upstream), reply_sha256=v.sha(reply), wire_sha256=v.sha(wire))
        self._channel = channel
        return wire, receipt
