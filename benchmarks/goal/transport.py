"""Trusted POSIX driver binding. No CLI, key discovery, endpoint override or protocol conversion."""
import http.client
import multiprocessing
import signal
import socket
import ssl
import time

from . import meter

# Same destinations and byte limit as benchmarks/live/runner.py. The service
# version, account and price must still be confirmed by the driver's preflight.
_PATHS = {'chat': '/chat/completions', 'responses': '/responses'}
_LIMIT = 1048576
_KEY_CAP = 16384  # MU_HTTP_KEY_CAP in adapters/shared/http.h


def _remaining(deadline):
    wall, monotonic = deadline
    left = min(wall-time.time_ns(), monotonic-time.monotonic_ns())
    if left <= 0:
        raise TimeoutError
    return left / 1_000_000_000


def _deadline(deadline_ms):
    wall = deadline_ms * 1_000_000
    end = wall, time.monotonic_ns() + (wall-time.time_ns())
    _remaining(end)
    return end


def _post(path, key, body, deadline):
    # Use the client TLS defaults without enabling environment-driven TLS key logging.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    context.set_alpn_protocols(['http/1.1'])
    conn = http.client.HTTPSConnection('api.deepseek.com', context=context, timeout=_remaining(deadline))
    try:
        conn.set_debuglevel(0)
        conn.connect()
        _remaining(deadline)
        conn.request('POST', path, body, {'Content-Type': 'application/json', 'Authorization': 'Bearer '+key,
                                         'Accept-Encoding': 'identity', 'Connection': 'close'})
        with conn.getresponse() as reply:
            if reply.status != 200:
                return reply.status, b''
            # A bounded HTTPResponse.read(n) can return a short fixed-length
            # body at EOF. Require explicit framing and check the exact length.
            length = reply.getheader('Content-Length')
            encoding = reply.getheader('Transfer-Encoding')
            if reply.getheader('Content-Encoding', 'identity').lower() != 'identity':
                raise ValueError('encoded response')
            if encoding is not None:
                if length is not None or encoding.lower() != 'chunked':
                    raise ValueError('ambiguous transfer')
            elif not length or not length.isascii() or not length.isdecimal() or int(length) > _LIMIT:
                raise ValueError('invalid length')
            raw = reply.read(_LIMIT+1)
            if len(raw) > _LIMIT or (length is not None and len(raw) != int(length)):
                raise ValueError('incomplete or oversized response')
            return reply.status, raw
    finally:
        conn.close()


def _read(link, limit, deadline):
    result = bytearray()
    while len(result) <= limit:
        link.settimeout(_remaining(deadline))
        data = link.recv(min(65536, limit+1-len(result)))
        if not data:
            return bytes(result)
        result.extend(data)
    raise ValueError('local frame limit')


def _worker(link, path, deadline):
    # A socket timeout alone cannot bound DNS or repeated small reads. This
    # private process has its own timer even if its supervisor disappears.
    try:
        signal.signal(signal.SIGALRM, signal.SIG_DFL)
        signal.setitimer(signal.ITIMER_REAL, _remaining(deadline))
        with link:
            packet = _read(link, 4+_KEY_CAP+_LIMIT, deadline)
            key, body = packet[4:].split(b'\n', 1)
            # A parent interruption can also produce EOF in the middle of a request.
            if len(body) != int.from_bytes(packet[:4], 'big') or not 0 < len(body) <= _LIMIT:
                raise ValueError('partial request')
            status, raw = _post(path, key.decode('ascii'), body, deadline)
            link.settimeout(_remaining(deadline))
            link.sendall(status.to_bytes(2, 'big') + raw)
    except BaseException:
        # Do not let multiprocessing print exception text, headers or bodies.
        raise SystemExit(1) from None


def _exchange(path, key, body, deadline_ms):
    deadline = _deadline(deadline_ms)
    parent, child = socket.socketpair()
    with parent, child:
        proc = multiprocessing.get_context('spawn').Process(target=_worker, args=(child, path, deadline))
        try:
            proc.start()
            child.close()
            parent.settimeout(_remaining(deadline))
            parent.sendall(len(body).to_bytes(4, 'big') + key.encode('ascii') + b'\n' + body)
            parent.shutdown(socket.SHUT_WR)
            wire = _read(parent, _LIMIT+2, deadline)
            proc.join(_remaining(deadline))
            _remaining(deadline)
            if proc.exitcode != 0 or len(wire) < 2:
                raise ValueError('transport failed')
            return int.from_bytes(wire[:2], 'big'), wire[2:]
        finally:
            if proc.pid is not None:
                if proc.is_alive():
                    proc.kill()
                proc.join()
            proc.close()


def deepseek_meter(book, position, protocol, preflight, key, *, trial=1, revoked=None):
    """Bind one authorized attempt. The trusted caller owns the key and preflight.

    Invoke from a spawn-safe POSIX driver. Only Meter.exchange may dispatch,
    after the frozen policy, proof and durable reservation have all passed.
    An explicitly amended replacement still uses the original shared journal.
    """
    terms = meter.approval(book.policy)
    if (terms.get('synthetic', False) is not False or book.policy['service'] != 'DeepSeek'
            or protocol not in _PATHS or terms['api_model'] != 'deepseek-flash'
            or type(key) is not str or not 0 < len(key) < _KEY_CAP or not key.isascii()
            or not key.isprintable() or ' ' in key):
        raise ValueError('invalid DeepSeek binding')

    def send_once(kind, body, deadline_ms):
        if kind != protocol or type(body) is not bytes or not 0 < len(body) <= _LIMIT:
            raise ValueError('invalid request envelope')
        return _exchange(_PATHS[kind], key, body, deadline_ms)

    return meter.Meter(book, position, protocol, preflight, send_once, trial=trial, revoked=revoked)
