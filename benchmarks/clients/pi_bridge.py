"""Receive one complete callback per Pi operation, never a project-supplied command."""
import json
if __package__:
    from . import cli_stream
else:
    import cli_stream


class Bridge:
    """Own one authenticated socketpair endpoint and one Pi session.

    Only the intended Pi process inherits the other endpoint. Call once per
    readable event. Any exception, including a lost acknowledgement, is
    terminal. The supervisor owns teardown and all execution deadlines.
    """
    def __init__(self, peer, session, deadline_ns):
        self.stream, self.session = cli_stream.Stream(peer, deadline_ns), session
        self.installed = False
        self.ready = True

    def handle(self):
        if not self.ready:
            raise ValueError('Pi bridge stopped')
        self.ready = False
        body = self.stream.receive()
        if not self.installed:
            if body != b'{"type":"installed"}':
                raise ValueError('Pi extension unavailable')
            reply = dict(ok=True)
        else:
            reply = self.session.handle(body)
        raw = json.dumps(reply, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
        self.stream.send(raw)
        self.ready = self.installed = True

    def post(self, body):
        self.stream.remaining()
        if not self.installed or not self.ready:
            self.ready = False
            raise ValueError('Pi endpoint unavailable')
        self.ready = False
        reply = self.session.post(body)
        self.ready = True
        return reply
