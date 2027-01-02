"""Dedicated benchmark build and trusted local wire. No account access or service selection."""
import argparse
import hashlib
import json
from pathlib import Path
import select
import shlex
import socket
import struct
import subprocess
import tempfile
import time


HEADER = struct.Struct('!4sIII')
TAG = b'mus1'
NATIVE_TAG = b'mus2'
NATIVE_REQUEST_BYTES = 1048576


def _require(ok):
    if not ok:
        raise ValueError('invalid study model channel')


def _read(sock, size, deadline, *, idle=False):
    data = bytearray()
    while len(data) < size:
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError('model channel deadline')
        sock.settimeout(left)
        part = sock.recv(size-len(data))
        if not part and not data and idle:
            return None
        _require(part)
        data.extend(part)
    return bytes(data)


def _next(events):
    # A new dispatch after a response proves admission of its action batch.
    # Reconcile these inferred request IDs against Store once the CLI closes.
    frames = [e for e in events if e['kind'] in ('model', 'reply')]
    if not frames:
        return 1, 1
    _require(len(frames) % 2 == 0 and frames[-1]['kind'] == 'reply')
    prev = frames[-1]
    try:
        choice, = json.loads(prev['body'])['choices']
        calls = choice['message']['tool_calls']
    except (ValueError, KeyError, TypeError, RecursionError):
        raise ValueError('unconfirmed prior model batch') from None
    _require(type(calls) is list and 1 <= len(calls) <= 8)
    return len(frames)//2+1, prev['request']+1+len(calls)


def step(sock, exchange, events, *, deadline=None, native=False):
    """Serve one frame on a fresh Run's exclusive local socket.

    Wait for readability first. Return False on idle EOF. exchange(seq, body)
    owns authorization, byte validation, accounting and the absolute service
    deadline. It returns (HTTP status, complete bytes) or raises. On any
    failure discard this endpoint, stop the Run and reconcile pending effects.
    Keep events in the trusted environment. Never call again after failure.
    A Run's optional absolute monotonic deadline narrows the transport timeout.
    Select native=True only for a mus2 study build. Never auto-detect the
    protocol from the request or retry an incompatible frame on a new channel.
    """
    _require(type(native) is bool)
    expected_tag, limit = (NATIVE_TAG, NATIVE_REQUEST_BYTES) if native else (TAG, 262144)
    _require(sock.family == socket.AF_UNIX and sock.type == socket.SOCK_STREAM)
    original = sock.gettimeout()
    end = time.monotonic() + 120
    if deadline is not None:
        end = min(end, deadline)
    try:
        header = _read(sock, HEADER.size, end, idle=True)
        if header is None:
            return False
        tag, seq, status, size = HEADER.unpack(header)
        expected, model = _next(events)
        _require(tag == expected_tag and seq == expected <= 70 and status == 0 and 0 < size <= limit)
        body = _read(sock, size, end)
        # The synchronous caller cannot pipeline or close before its response.
        _require(not select.select([sock], [], [], 0)[0])
        if time.monotonic() >= end:
            raise TimeoutError('model channel deadline')
        events.append(dict(kind='model', ns=time.monotonic_ns(), request=model, body=body))
        status, reply = exchange(seq, body)
        _require(type(status) is int and 200 <= status <= 599 and type(reply) is bytes and len(reply) <= 1048576)
        if reply:
            events.append(dict(kind='reply', ns=time.monotonic_ns(), request=model, body=reply))
        left = end-time.monotonic()
        if left <= 0:
            raise TimeoutError('model channel deadline')
        sock.settimeout(left)
        sock.sendall(HEADER.pack(expected_tag, seq, status, len(reply))+reply)
        return True
    finally:
        sock.settimeout(original)


def build(directory, *, native=False):
    """Relink a trusted Unix Makefiles build to mu-study or mu-study-native."""
    _require(type(native) is bool)
    directory = directory.resolve()
    args = shlex.split((directory/'CMakeFiles/mu.dir/link.txt').read_text())
    flags = {}
    for line in (directory/'CMakeFiles/mu_deepseek.dir/flags.make').read_text().splitlines():
        key, separator, value = line.partition(' = ')
        if separator:
            flags[key] = shlex.split(value)
    old = 'libmu_deepseek.a'
    entry = ('CMakeFiles/mu.dir/app/main.c.o', 'CMakeFiles/mu.dir/app/cli/run.c.o', 'libmu_provider.a',
             'libmu_chat.a', 'libmu_submission.a', 'libmu_host.a', 'libmu_store.a', 'libmu_task.a',
             'libmu_approval.a', 'libmu_tools.a', 'libmu_env.a', 'libmu_memory.a')
    _require(all(item in args for item in entry) and args.count(old) == args.count('-o') == 1
             and args[args.index('-o')+1] == 'mu')
    _require(not any('libmu_'+p+'.a' in args for p in (
        'codex','anthropic','kimi','glm','gemini','doubao','tui')))
    source = Path(__file__).resolve().with_name('model_post.c')

    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    proof = dict(entry={name: digest(directory/name) for name in entry}, source_sha256=digest(source),
                 replaced=old, product_sha256=digest(directory/'mu'))
    if native:
        proof.update(wire=NATIVE_TAG.decode(), request_bytes=NATIVE_REQUEST_BYTES)
    target = 'mu-study-native' if native else 'mu-study'
    define = '-DMU_STUDY_NATIVE=1' if native else '-UMU_STUDY_NATIVE'
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        tmp = Path(tmp)
        obj, output = tmp/'model_post.o', tmp/'mu-study'
        subprocess.run([args[0], *flags['C_DEFINES'], *flags['C_INCLUDES'], *flags['C_FLAGS'], define,
                        '-c', source, '-o', obj], cwd=directory, check=True)
        args[args.index('-o')+1] = str(output)
        args[args.index(old)] = str(obj)
        subprocess.run(args, cwd=directory, check=True)
        binary = output.read_bytes()
        _require(b'mu-r67-synthetic' in binary and b'https://api.deepseek.com/chat/completions' not in binary)
        _require(all(digest(directory/k) == value for k, value in proof['entry'].items())
                 and digest(directory/'mu') == proof['product_sha256'])
        proof.update(object_sha256=digest(obj), study_sha256=digest(output))
        output.replace(directory/target)
    return proof


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    parser.add_argument('--native', action='store_true', help='link mu-study-native using mus2 (1 MiB)')
    args = parser.parse_args()
    print(json.dumps(build(args.build, native=args.native), sort_keys=True))
