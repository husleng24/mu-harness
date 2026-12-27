"""One unprivileged loopback HTTP endpoint in the disconnected CLI guest."""
from pathlib import Path
import select
import socket
import sys

if __package__:
    from . import cli_stream, guest
else:
    import cli_stream
    import guest


class Control:
    """Supply the existing guest HTTP handler with one blocking, supervised exchange."""
    def __init__(self, name, stream, limit):
        self.endpoint = {'pi': '/v1/chat/completions', 'codex': '/responses'}[name]
        guest.check(type(limit) is int and 1 <= limit <= 70, 'unexpected request ceiling')
        self.stream, self.limit = stream, limit
        self.count, self.blocked = 0, False
        self.failure = None

    def exchange(self, body):
        guest.check(not self.failure and not self.blocked and type(body) is bytes
                    and 0 < len(body) <= guest.BODY_BYTES, 'unavailable CLI request')
        if self.count == self.limit:
            self.blocked = True
            raise OverflowError('dispatch budget')
        self.failure = 'unacknowledged request'
        self.stream.send(body)
        reply = self.stream.receive()
        self.count += 1
        self.failure = None
        return reply


class Handler(guest.Fixture):
    def do_POST(self):
        control = self.server.control
        lengths = self.headers.get_all('Content-Length', [])
        guest.check(len(lengths) == 1 and lengths[0].isascii() and lengths[0].isdigit()
                    and 'Transfer-Encoding' not in self.headers and 'Content-Encoding' not in self.headers,
                    'unsupported HTTP frame')
        self.connection.settimeout(control.stream.remaining())
        super().do_POST()


class _Server(guest.HTTPServer):
    def get_request(self):
        client, address = super().get_request()
        try:
            guest.check(address[0] == '127.0.0.1', 'unexpected CLI peer')
            client.settimeout(self.control.stream.remaining())
            return client, address
        except BaseException:
            client.close()
            raise

    def handle_error(self, request, client_address):
        # Never log client-supplied bytes or continue after an uncertain reply.
        self.control.failure = 'incomplete HTTP exchange'


def serve(name, fd, deadline_ns, limit):
    """Run as the guest driver, with no model key, console, workspace access or project grants.

    The supervisor verifies the only client, isolates all project processes
    from this loopback and terminates the driver if any exchange fails.
    Closing its write end after client exit requests a clean stop.
    """
    guest.check(sys.platform == 'linux' and sys.flags.isolated and Path('/privileged').is_file()
                and Path('/suite').read_bytes() == b'r41\n'
                and b'rdinit=/init' in Path('/proc/cmdline').read_bytes().split()
                and Path('/proc/self/cgroup').read_bytes() == b'0::/suite\n',
                'dedicated guest required')
    guest.identity(guest.DRIVER)
    guest.check(name in guest.ENTRY and socket.if_nameindex() == [(1, 'lo')], 'unexpected guest network')
    with socket.socket(fileno=fd) as peer, _Server(('127.0.0.1', 0), Handler) as server:
        stream = cli_stream.Stream(peer, deadline_ns)
        server.control = control = Control(name, stream, limit)
        server.channel = ()
        stream.send(str(server.server_port).encode())
        while True:
            readable, _, _ = select.select([peer, server], [], [], stream.remaining())
            if peer in readable:
                guest.check(peer.recv(1) == b'' and not control.failure and control.count,
                            'unexpected HTTP shutdown')
                stream.send(guest.compact(dict(count=control.count, blocked=control.blocked)).encode())
                return
            guest.check(readable == [server] and not control.blocked, 'unexpected client request')
            previous = control.count
            server.handle_request()
            guest.check(not control.failure and (control.blocked or control.count == previous+1),
                        'invalid CLI exchange')


class Supervisor:
    """Call session.post exactly once per complete body. Never retry lost delivery."""
    def __init__(self, peer, deadline_ns):
        self.stream = cli_stream.Stream(peer, deadline_ns)
        self.count = 0
        self.ready = False

    def start(self):
        guest.check(not self.ready and self.count == 0, 'CLI already started')
        self.count = -1
        raw = self.stream.receive(5)
        guest.check(raw.isdigit() and 1024 <= int(raw) <= 65535, 'invalid CLI port')
        self.count, self.ready = 0, True
        return 'http://127.0.0.1:'+raw.decode()

    def handle(self, session):
        guest.check(self.ready and self.count < 70, 'CLI endpoint closed')
        self.ready = False
        body = self.stream.receive(guest.BODY_BYTES)
        reply = session.post(body)
        self.stream.send(reply)
        self.count += 1
        self.ready = True

    def close(self):
        guest.check(self.ready and self.count, 'CLI exchange incomplete')
        self.ready = False
        self.stream.peer.shutdown(socket.SHUT_WR)
        report = self.stream.receive(128)
        for blocked in (False, True):
            if report == guest.compact(dict(count=self.count, blocked=blocked)).encode():
                return blocked
        raise ValueError('HTTP dispatch counts differ')
