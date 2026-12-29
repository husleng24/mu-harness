"""Trusted POSIX driver binding. No CLI, key discovery, endpoint override or protocol conversion."""
import http.client
import multiprocessing
import re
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
_REPORT_CAP = 256
OUTCOMES = frozenset({'complete', 'interrupted', 'timeout', 'malformed', 'oversized'})
ERROR_TYPES = frozenset({'server_error', 'authentication_error', 'invalid_request_error',
                         'permission_error', 'rate_limit_error', 'insufficient_quota'})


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


class _Lines:
    """http.client accepts EOF in place of the empty line ending headers or trailers."""

    def __init__(self, stream):
        self.read, self.close, self.flush = stream.read, stream.close, stream.flush
        self._line = stream.readline

    def readline(self, limit):
        line = self._line(limit)
        if len(line) >= limit:
            raise OverflowError
        if not line.endswith(b'\r\n'):
            raise http.client.IncompleteRead(b'')
        return line


class _Response(http.client.HTTPResponse):
    def begin(self):
        self.fp = _Lines(self.fp)
        super().begin()


def _body(reply):
    length = reply.getheader('Content-Length')
    encoding = reply.getheader('Transfer-Encoding')
    if reply.headers.defects or reply.getheader('Content-Encoding', 'identity').lower() != 'identity':
        raise ValueError('invalid headers')
    if encoding is None:
        if not length or not length.isascii() or not length.isdecimal():
            raise ValueError('invalid length')
        if int(length) > _LIMIT:
            raise OverflowError
        # A bounded read can return a short fixed-length body at EOF.
        raw = reply.read(_LIMIT+1)
        if len(raw) != int(length):
            raise http.client.IncompleteRead(b'')
        return raw
    if length is not None or encoding.lower() != 'chunked':
        raise ValueError('ambiguous transfer')

    # The standard chunk decoder skips two bytes without checking the delimiter.
    # Require the final zero chunk and a terminated trailer before reporting completion.
    data = bytearray()
    while True:
        size = reply.fp.readline(65537).split(b';', 1)[0].removesuffix(b'\r\n')
        if not re.fullmatch(rb'[0-9a-fA-F]+', size):
            raise ValueError('invalid chunk size')
        n = int(size, 16)
        if n == 0:
            if http.client.parse_headers(reply.fp).defects:
                raise ValueError('invalid trailer')
            return bytes(data)
        if n > _LIMIT-len(data):
            raise OverflowError
        chunk = reply.fp.read(n+2)
        if len(chunk) != n+2:
            raise http.client.IncompleteRead(b'')
        if not chunk.endswith(b'\r\n'):
            raise ValueError('invalid chunk end')
        data.extend(chunk[:-2])


def _send(path, key, body, deadline, facts):
    # Use the client TLS defaults without enabling environment-driven TLS key logging.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    context.set_alpn_protocols(['http/1.1'])
    conn = http.client.HTTPSConnection('api.deepseek.com', context=context, timeout=_remaining(deadline))
    try:
        conn.response_class = _Response
        conn.set_debuglevel(0)
        conn.connect()
        _remaining(deadline)
        conn.request('POST', path, body, {'Content-Type': 'application/json', 'Authorization': 'Bearer '+key,
                                         'Accept-Encoding': 'identity', 'Connection': 'close'})
        with conn.getresponse() as reply:
            if not 100 <= reply.status <= 599:
                raise ValueError('invalid status')
            facts['status'] = reply.status
            identifier = reply.getheader('X-Request-Id')
            if identifier and re.fullmatch(r'[A-Za-z0-9_.:-]{1,256}', identifier):
                facts['request_id_sha256'] = meter.v.sha(identifier.encode())
            return _body(reply)
    finally:
        conn.close()


def _error_type(raw):
    # An HTTP error can be complete without a recognizable JSON error.
    try:
        error = meter.v.parse(raw.decode('utf-8')).get('error')
    except (ValueError, RecursionError):
        return None
    kind = error.get('type') if isinstance(error, dict) else None
    return kind if isinstance(kind, str) and kind in ERROR_TYPES else None


def _facts(outcome):
    return dict(status=None, outcome=outcome, request_id_sha256=None, error_type=None)


def _post(path, key, body, deadline, *, report=False):
    facts, raw = _facts('interrupted'), b''
    try:
        payload = _send(path, key, body, deadline, facts)
        if facts['status'] == 200:
            raw = payload
        else:
            facts['error_type'] = _error_type(payload)
        facts['outcome'] = 'complete'
    except TimeoutError:
        facts['outcome'] = 'timeout'
    except (OSError, http.client.IncompleteRead):
        if not report and facts['status'] is None:
            raise
    except OverflowError:
        facts['outcome'] = 'oversized'
    except (ValueError, http.client.HTTPException):
        facts['outcome'] = 'malformed'
    if report:
        return facts, raw
    return _legacy(facts, raw)


def _legacy(facts, raw):
    # Legacy consumers reject all non-200 statuses and require exact 200 bytes.
    if facts['status'] is None or (facts['status'] == 200 and facts['outcome'] != 'complete'):
        raise ValueError('transport failed')
    return facts['status'], raw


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
            facts, raw = _post(path, key.decode('ascii'), body, deadline, report=True)
            link.settimeout(_remaining(deadline))
            link.sendall(meter.v.canonical(facts).encode() + b'\n' + raw)
    except BaseException:
        # Do not let multiprocessing print exception text, headers or bodies.
        raise SystemExit(1) from None


def _supervise(path, key, body, deadline_ms):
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
            wire = _read(parent, _LIMIT+_REPORT_CAP, deadline)
            proc.join(_remaining(deadline))
            _remaining(deadline)
            if proc.exitcode != 0:
                raise ValueError('transport failed')
            report, raw = wire.split(b'\n', 1)
            if len(report) >= _REPORT_CAP or len(raw) > _LIMIT:
                raise ValueError('local frame limit')
            return meter.v.parse(report), raw
        finally:
            if proc.pid is not None:
                if proc.is_alive():
                    proc.kill()
                proc.join()
            proc.close()


def _valid_key(key):
    return type(key) is str and 0 < len(key) < _KEY_CAP and key.isascii() and key.isprintable() and ' ' not in key


def exchange_once(path, key, body, deadline_ms):
    """Send one pre-authorized request. Only a complete HTTP 200 carries private bytes.

    The supervisor must validate usage and protocol separately. A known status
    alone does not establish termination, authorize another request or settle cost.
    """
    if path not in _PATHS.values() or not _valid_key(key) or type(body) is not bytes or not 0 < len(body) <= _LIMIT:
        raise ValueError('invalid request envelope')
    try:
        return _supervise(path, key, body, deadline_ms)
    except TimeoutError:
        return _facts('timeout'), b''
    except (OSError, ValueError):
        return _facts('interrupted'), b''


def _exchange(path, key, body, deadline_ms):
    return _legacy(*exchange_once(path, key, body, deadline_ms))


def deepseek_meter(book, position, protocol, preflight, key, *, trial=1, revoked=None):
    """Bind one authorized attempt. The trusted caller owns the key and preflight.

    Invoke from a spawn-safe POSIX driver. Only Meter.exchange may dispatch,
    after the frozen policy, proof and durable reservation have all passed.
    An explicitly amended replacement still uses the original shared journal.
    """
    terms = meter.approval(book.policy)
    if (terms.get('synthetic', False) is not False or book.policy['service'] != 'DeepSeek'
            or protocol not in _PATHS or terms['api_model'] != 'deepseek-flash' or not _valid_key(key)):
        raise ValueError('invalid DeepSeek binding')

    def send_once(kind, body, deadline_ms):
        if kind != protocol or type(body) is not bytes or not 0 < len(body) <= _LIMIT:
            raise ValueError('invalid request envelope')
        return _exchange(_PATHS[kind], key, body, deadline_ms)

    return meter.Meter(book, position, protocol, preflight, send_once, trial=trial, revoked=revoked)
