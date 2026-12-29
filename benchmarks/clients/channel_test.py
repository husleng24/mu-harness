"""Outer HTTP transport for single-use pinned TLS peers."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from threading import Lock
import base64
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
from pathlib import Path
import re
import ssl
import stat
import struct
import subprocess
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
from channel_fixture import MAX_FLIGHT, Peer

HOST = r'[a-z0-9-]{1,63}\.trycloudflare\.com'
MAX = MAX_FLIGHT
# A study reply can exceed the point where the outer route stalled (18711 bytes).
# Keep exactly one encrypted flight, overwritten only by the next TLS operation.
PART = 8192
HEADER = struct.Struct('!32sII')
EXTRA_READS = 3
BINARY = '758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2'


def check(ok):
    if not ok:
        raise ValueError('invalid synthetic exchange')


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def publish(file, data):
    tmp = file.with_suffix('.partial')
    with tmp.open('x') as f:
        json.dump(data, f, sort_keys=True, separators=(',', ':'))
        f.write('\n')
    tmp.rename(file)


def private(folder):
    info = folder.lstat()
    check(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077)
    return folder/'endpoint.pem', folder/'endpoint.key'


def identity(folder):
    cert, key = private(folder)
    check(not os.path.lexists(cert) and not os.path.lexists(key))
    # Both short-lived identities are self-signed leaves. Their pins are
    # exchanged via the approved branch and the exact run's ready artifact.
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1',
                    '-nodes', '-days', '1', '-subj', '/CN=mu-test.invalid',
                    '-addext', 'subjectAltName=DNS:mu-test.invalid', '-addext', 'basicConstraints=critical,CA:FALSE',
                    '-addext', 'keyUsage=critical,digitalSignature', '-addext', 'extendedKeyUsage=serverAuth,clientAuth',
                    '-keyout', key, '-out', cert], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, check=True, timeout=10)
    check(not key.stat().st_mode & 0o077)
    return sha(cert.read_bytes())


def phase(name):
    # No hostname, peer input, exception text or response bytes enter the log.
    print('FIXTURE', name, flush=True)


def packet(data, cert, maximum=MAX):
    check(0 < len(data) <= maximum and 0 < len(cert) <= 2048)
    return json.dumps(dict(certificate=cert.decode('ascii'), frame=base64.b64encode(data).decode('ascii')),
                      separators=(',', ':')).encode('ascii')


def unpack(raw, pin, maximum=MAX):
    check(0 < len(raw) <= 2*maximum)
    parts = json.loads(raw.decode('ascii'))
    cert = parts['certificate'].encode('ascii')
    check(sha(cert) == pin)
    data = base64.b64decode(parts['frame'], validate=True)
    check(packet(data, cert, maximum) == raw)
    return cert, data


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def log_message(self, *args):
        pass

    def do_POST(self):
        server = self.server
        try:
            check(self.path == '/fixture' and not self.headers.get_all('Transfer-Encoding'))
            length, = self.headers.get_all('Content-Length')
            check(length.isdecimal() and 0 < int(length) <= 2*server.maximum)
            raw = self.rfile.read(int(length))
            check(len(raw) == int(length))
            cert, data = unpack(raw, server.pin, server.maximum)
        except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError):
            self.send_error(400)
            return
        # No routing, path, application message or command comes from HTTP.
        if server.peer is None:
            if server.delivery is None:
                server.peer = Peer(*private(server.folder), cert, server.run_id, server=True)
            else:
                from study_tls import Server
                server.peer = Server(*private(server.folder), cert, server.run_id, server.delivery.handle)
        phase('server_received')
        server.steps += 1
        check(server.steps <= (3 if server.delivery is None else server.delivery.flights))
        result = server.peer.step(data)
        phase('server_processed')
        check(0 < len(result) <= server.maximum)
        if server.delivery is None:
            self._write(result)
            return
        server.reply = (hashlib.sha256(raw).digest(), result)
        server.reads_left = (len(result)-1)//PART + EXTRA_READS
        self._part(0)

    def do_GET(self):
        # Immutable transport bytes only. No access to the TLS or study state
        # machine, authorization pipe, command executor, filesystem or meter.
        server = self.server
        try:
            check(self.path == '/reply' and server.reply and server.reads_left > 0)
            token, = self.headers.get_all('X-Mu-Flight') or ()
            index, = self.headers.get_all('X-Mu-Part') or ()
            check(token == server.reply[0].hex() and re.fullmatch('0|[1-9][0-9]{0,2}', index))
            check(int(index)*PART < len(server.reply[1]))
        except ValueError:
            self.send_error(404)
            return
        server.reads_left -= 1
        self._part(int(index))

    def _part(self, index):
        token, flight = self.server.reply
        start = index*PART
        try:
            self._write(HEADER.pack(token, index, len(flight))+flight[start:start+PART])
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            # Only the already computed ciphertext remains readable.
            phase('server_reply_interrupted')

    def _write(self, result):
        self.send_response(200)
        self.send_header('Content-Type', 'application/octet-stream')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(result)))
        self.end_headers()
        self.wfile.write(result)
        self.wfile.flush()
        phase('server_sent')


class FixtureServer(HTTPServer):
    timeout = 1
    peer = reply = None
    reads_left = 0
    steps = 0
    failed = False

    def handle_error(self, request, client_address):
        self.failed = True


def endpoint_stop(output):
    """Only a fixed category, never the endpoint address, remote body or log."""
    lower = output.lower()
    for marker, category in (('too many', 'throttled'), ('status code 429', 'throttled'), ('timeout', 'timeout'),
                             ('x509', 'certificate'), ('lookup', 'resolution'), ('refused', 'refused'),
                             ('failed to request quick tunnel', 'provisioning'),
                             ('failed to create quick tunnel', 'provisioning')):
        if marker in lower:
            return category
    return 'closed'


def ready(folder, server, endpoint):
    name = folder/'cloud.log'
    deadline = time.monotonic()+60
    while time.monotonic() < deadline:
        if name.stat().st_size >= 262144:
            phase('endpoint_capacity')
            raise ValueError('endpoint capacity')
        output = name.read_text(errors='replace')
        if endpoint.poll() is not None:
            phase('endpoint_'+endpoint_stop(output))
            raise ValueError('unavailable endpoint')
        domain = re.search(r'https://('+HOST+r')(?=[\s/]|$)', output)
        if domain and 'Registered tunnel connection' in output:
            publish(folder/'ready.json', dict(run=server.run_id, host=domain[1],
                                              certificate=private(folder)[0].read_text()))
            return
        time.sleep(0.25)
    phase('endpoint_deadline')
    raise TimeoutError('no public endpoint')


def serve(folder, run, pin, *, delivery=None):
    check(sys.platform == 'linux' and os.getuid() != 0 and re.fullmatch('[a-f0-9]{64}', pin))
    binary = folder/'cloudflared'
    check(binary.is_file() and not binary.is_symlink() and binary.stat().st_size == 40733367
          and sha(binary.read_bytes()) == BINARY)
    identity(folder)
    with FixtureServer(('127.0.0.1', 0), Handler) as httpd, (folder/'cloud.log').open('xb') as log:
        httpd.folder, httpd.run_id, httpd.pin = folder, run, pin
        httpd.delivery, httpd.maximum = delivery, MAX
        if delivery is not None:
            from study_tls import MAX_FLIGHT
            httpd.maximum = MAX_FLIGHT
        port = httpd.server_address[1]
        args = [binary, 'tunnel', '--no-autoupdate', '--protocol', 'http2',
                '--url', f'http://127.0.0.1:{port}']
        process = subprocess.Popen(args, cwd=folder, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                   env=dict(PATH='/usr/bin:/bin', HOME=str(folder), LC_ALL='C'))
        try:
            ready(folder, httpd, process)
            phase('server_ready')
            deadline = time.monotonic()+(300 if delivery is None else delivery.seconds)
            while httpd.peer is None or not httpd.peer.done:
                check(not httpd.failed and time.monotonic() < deadline and process.poll() is None)
                check(delivery is None or not delivery.failed.is_set())
                httpd.handle_request()
            check(not httpd.failed and (httpd.steps == 3 if delivery is None else delivery.finished))
            result = httpd.peer.receipt()
            phase('server_closed')
            # Let the last response leave before tearing down the endpoint.
            time.sleep(3)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            private(folder)[1].unlink()
            phase('server_stopped')
    return result


def validate_ready(doc, run):
    check(set(doc) == {'host', 'run', 'certificate'} and doc['run'] == run
          and re.fullmatch(HOST, doc['host']) and not doc['host'].startswith('-')
          and not doc['host'].endswith('-.trycloudflare.com'))
    remote = doc['certificate'].encode('ascii')
    check(0 < len(remote) <= 2048 and remote.count(b'-----BEGIN') == 1
          and remote.startswith(b'-----BEGIN CERTIFICATE-----\n') and remote.endswith(b'-----END CERTIFICATE-----\n'))
    return remote


def connection(host, context):
    # Honor the Mac's existing HTTPS route. Only a local, credential-free
    # system proxy is in scope. Keep the original destination and TLS checks.
    settings = urllib.request.getproxies()
    if 'https' not in settings or urllib.request.proxy_bypass(host):
        return http.client.HTTPSConnection(host, timeout=15, context=context)
    route = urllib.parse.urlsplit(settings['https'])
    check(route.scheme == 'http' and route.hostname in ('127.0.0.1', '::1', 'localhost')
          and route.port and route.username is None and route.password is None
          and not route.query and not route.fragment and route.path in ('', '/'))
    conn = http.client.HTTPSConnection(route.hostname, route.port, timeout=15, context=context)
    conn.set_tunnel(host, 443)
    phase('client_system_proxy')
    return conn


class _TimedReader(io.RawIOBase):
    """Keep the socket file alive after Connection: close detaches it from the HTTPConnection."""

    def __init__(self):
        self.deadline = time.monotonic()+15
        self.stream = None

    def response(self, sock, *args, **kwargs):
        self.sock = sock
        return http.client.HTTPResponse(self, *args, **kwargs)

    def makefile(self, mode):
        check(mode == 'rb' and self.stream is None)
        self.stream = self.sock.makefile(mode, buffering=0)
        return io.BufferedReader(self)

    def readable(self):
        return True

    def remaining(self):
        left = self.deadline-time.monotonic()
        if left <= 0:
            raise TimeoutError('outer response deadline')
        return left

    def readinto(self, buffer):
        # Even one HTTPResponse.read1 can consume multiple network reads
        # for chunk headers and trailers. Charge them to the same deadline.
        self.sock.settimeout(self.remaining())
        return self.stream.readinto(buffer)

    def close(self):
        if self.stream is not None:
            self.stream.close()
        super().close()


def _receive(conn, maximum):
    with _TimedReader() as reader:
        conn.response_class = reader.response
        try:
            response = conn.getresponse()
            reader.remaining()
        except TimeoutError:
            phase('client_headers_timeout')
            raise TimeoutError('response headers') from None
        with response:
            reader.deadline = time.monotonic()+60
            phase('client_headers')
            check(response.status == 200 and response.getheader('Content-Type') == 'application/octet-stream')
            length = response.getheader('Content-Length')
            check((response.chunked and length is None) or
                  (not response.chunked and response.length is not None
                   and 0 < response.length <= maximum and length == str(response.length)))
            payload = bytearray()
            try:
                while len(payload) <= maximum:
                    part = response.read1(maximum+1-len(payload))
                    reader.remaining()
                    if not part:
                        break
                    payload.extend(part)
            except TimeoutError:
                phase('client_body_timeout bytes='+str(len(payload)))
                raise TimeoutError('response body') from None
            if not response.chunked and length != str(len(payload)):
                raise _TruncatedReply('incomplete response')
            check(0 < len(payload) <= maximum)
            phase('client_received')
            return bytes(payload)


class _TruncatedReply(ValueError):
    pass


class _LostReply(TimeoutError):
    pass


def _http(host, context, maximum, body, headers=None, *, segmented=False, initial=False, recovery=None):
    # Only outbound HTTPS to the reviewed run's temporary host. No redirects,
    # credential helpers, borrowed client headers or retried submissions.
    conn = connection(host, context)
    try:
        # An EOF while establishing *outer* HTTPS has sent no application
        # bytes. Keep the exact inner TLS flight private until connected.
        # At attachment the newly published route can still close the
        # outer handshake. Spend at most 31 s on backoff within the
        # existing 300 s attachment window, never after a request starts.
        connections = 6 if initial else 3
        for attempt in range(connections):
            # A shared route outage can align all four tail readers. Stagger
            # only their retries. First connections and reads stay concurrent.
            with recovery if attempt and recovery is not None else nullcontext():
                if attempt:
                    time.sleep(1 << (attempt-1))
                    conn = connection(host, context)
                phase('client_connecting')
                try:
                    conn.connect()
                    break
                except ssl.SSLEOFError:
                    phase('client_tls_eof')
                    if attempt+1 == connections:
                        # Only an immutable saved-part GET may use the remaining
                        # shared read budget. A submission never follows this path.
                        if segmented and headers is not None and body is None:
                            raise _LostReply('saved read not connected') from None
                        raise
                    conn.close()
                except TimeoutError as failure:
                    if 'handshake' in str(failure).lower():
                        phase('client_tls_timeout')
                    raise
        phase('client_connected')
        if headers is None:
            conn.request('POST', '/fixture', body, {'Content-Type': 'application/json', 'Connection': 'close'})
        else:
            conn.request('GET', '/reply', headers=headers)
        phase('client_sent')
        try:
            return _receive(conn, maximum)
        except (TimeoutError, ConnectionError, ssl.SSLEOFError, http.client.IncompleteRead, _TruncatedReply):
            if not segmented:
                raise
            raise _LostReply('incomplete study segment') from None
    finally:
        conn.close()
        phase('client_http_closed')


def post(host, body, maximum=MAX, *, initial=False):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    if maximum <= MAX:
        return _http(host, context, maximum, body)
    token = hashlib.sha256(body).digest()
    loss_lock = Lock()
    recovery = Lock()
    remaining = EXTRA_READS

    def read(index, total, *, submit=False):
        nonlocal remaining
        while True:
            headers = None if submit else {
                'X-Mu-Flight': token.hex(), 'X-Mu-Part': str(index),
                'Connection': 'close', 'Cache-Control': 'no-store'}
            try:
                part = _http(host, context, HEADER.size+PART, body if submit else None, headers,
                             segmented=True, initial=initial and submit, recovery=recovery)
                break
            except _LostReply:
                # One recovery allowance across all parts. No worker submits a POST.
                submit = False
                with loss_lock:
                    if not remaining:
                        raise
                    remaining -= 1
                phase('client_read_saved_part')
        check(len(part) > HEADER.size)
        actual, number, size = HEADER.unpack_from(part)
        check(actual == token and number == index and index*PART < size <= maximum
              and (total is None or size == total)
              and len(part)-HEADER.size == min(PART, size-index*PART))
        return size, part[HEADER.size:]

    total, first = read(0, None, submit=True)
    result = bytearray(first)
    count = (total+PART-1)//PART
    # Keep the initial cut-and-resume probe at its exact sequential offset.
    # Only the immutable tail can overlap. Drain each batch in wire order
    # before scheduling more reads or advancing the application session.
    for index in range(1, min(3, count)):
        result.extend(read(index, total)[1])
    if count > 3:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for start in range(3, count, 4):
                reads = [pool.submit(read, i, total) for i in range(start, min(count, start+4))]
                for future in reads:
                    result.extend(future.result()[1])
    check(len(result) == total)
    return bytes(result)


def client(folder, run):
    check((folder/'ready.json').stat().st_size <= 4096)
    doc = json.loads((folder/'ready.json').read_bytes())
    remote = validate_ready(doc, run)
    cert, key = private(folder)
    peer = Peer(cert, key, remote, run, server=False)
    data = peer.step(b'')
    phase('client_ready')
    for _ in range(3):
        data = peer.step(post(doc['host'], packet(data, cert.read_bytes())))
        phase('client_processed')
    check(peer.done and not data)
    phase('client_closed')
    return peer.receipt()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('side', choices=['identity', 'server', 'client'])
    parser.add_argument('folder', type=Path)
    parser.add_argument('--run')
    parser.add_argument('--pin')
    args = parser.parse_args()
    os.umask(0o077)
    root = args.folder.absolute()
    try:
        private(root)
        if args.side == 'identity':
            print(identity(root))
        else:
            check(re.fullmatch('[1-9][0-9]{0,18}', args.run))
            result = serve(root, args.run, args.pin) if args.side == 'server' else client(root, args.run)
            publish(root/'checked.json', result)
    except Exception as exc:
        print('Synthetic test stopped', type(exc).__name__, file=sys.stderr)
        sys.exit(1)
