"""One HTTPX delivery preflight. Desktop and isolated driver must agree on all 32 records."""
import argparse
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import channel_test as endpoint
from channel_test import check, sha
import guest
import linked_delivery
import study_tls

KEYS = tuple(f'mu-{tag}-{decision}-{seq}'.encode()
             for tag in 'ab' for decision in ('no', 'yes') for seq in range(1, 9))


class Delivery:
    """One authenticated desktop and one fresh KVM child. No retry or offline reply path."""

    flag = '--linked-delivery'
    seconds = 900
    flights = 256

    def __init__(self, folder, run, pin):
        self.folder, self.run, self.pin = folder, run, pin
        self.started = threading.Event()
        self.failed = threading.Event()
        self.finished = False
        self.outgoing, self.incoming = Queue(1), Queue(1)
        self.pending = None
        self.count = 0
        self.proof = None
        self.thread = threading.Thread(target=self._serve)

    def _serve(self):
        try:
            self.proof = endpoint.serve(self.folder, self.run, self.pin, delivery=self)
        except Exception:
            self.failed.set()

    def handle(self, reply):
        """Consume a vote, model response or poll, then wait briefly for the next record."""
        check(not self.failed.is_set() and not self.finished)
        if not self.started.is_set():
            check(reply == b'begin')
            self.started.set()
        elif self.pending is None:
            check(reply == b'poll')
        else:
            key, raw = reply.split(b' ', 1)
            check(key == self.pending and 0 < len(raw) <= guest.BODY_BYTES)
            if self.count % 2 == 0:
                check(raw in (b'true', b'false'))
            else:
                check(raw.startswith(b'{') and raw.endswith(b'}') and not any(b in raw for b in (b'\r', b'\n', b'\0')))
            self.pending = None
            self.count += 1
            self.incoming.put_nowait(raw)
        try:
            message = self.outgoing.get(timeout=4)
        except Empty:
            check(not self.failed.is_set())
            return b'wait'
        if self.count == len(KEYS):
            check(message.startswith(b'checked '))
            self.finished = True
        else:
            self.pending = KEYS[self.count]
            check(message.startswith(self.pending+b' '))
        return message

    def _console(self, source, dest):
        """Only the expected fixture frames leave the runner. Never log raw console data."""
        transcript = bytearray()
        sent = 0
        while line := source.readline(guest.BODY_BYTES+80):
            check(line.endswith(b'\n') and not self.failed.is_set())
            if not line.startswith(b'EXCHANGE '):
                check(len(transcript)+len(line) <= 8*1048576)
                transcript += line
                continue
            frame = line[9:-1].removesuffix(b'\r')
            key, body = frame.split(b' ', 1)
            check(sent < len(KEYS) and key == KEYS[sent] and 0 < len(body) <= guest.BODY_BYTES)
            self.outgoing.put_nowait(frame)
            raw = self.incoming.get(timeout=15)
            check(not self.failed.is_set())
            guest.write_reply(dest, key, raw, sha(raw))
            sent += 1
            if sent % 8 == 0:
                print('Completed synthetic case', sent//8, flush=True)
        return bytes(transcript)

    def process(self, args, env):
        """Called only after the public D1 input and offline grader have been checked."""
        check(args[-1] == self.flag and not self.thread.ident)
        self._attach()
        return self._worker(args, env)

    def _attach(self):
        self.thread.start()
        deadline = time.monotonic()+300
        while not self.started.wait(0.25):
            check(not self.failed.is_set() and time.monotonic() < deadline)

    def _worker(self, args, env):
        with subprocess.Popen(args, env=env, start_new_session=True, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
            try:
                transcript = self._console(child.stdout, child.stdin)
                status = child.wait(timeout=5)
                return subprocess.CompletedProcess(args, status, transcript, b'')
            finally:
                if child.poll() is None:
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    child.wait()

    def complete(self, raw):
        check(self.count == len(KEYS) and not self.failed.is_set() and 0 < len(raw) <= 65536)
        self.outgoing.put_nowait(b'checked '+raw)
        self.thread.join(40)
        check(self.finished and self.proof and not self.failed.is_set())
        return dict(self.proof, synthetic=True, frames=self.count, result_sha256=sha(raw))

    def stop(self):
        self.failed.set()
        if self.thread.ident:
            self.thread.join()


def connection(folder, run):
    """Open only the preverified hosted endpoint with the local one-run identity."""
    check((folder/'ready.json').stat().st_size <= 4096)
    doc = json.loads((folder/'ready.json').read_bytes())
    remote = endpoint.validate_ready(doc, run)
    cert, key = endpoint.private(folder)
    pem = cert.read_bytes()

    initial = True

    def send(raw):
        nonlocal initial
        hello, initial = initial, False
        return endpoint.post(doc['host'], endpoint.packet(raw, pem, study_tls.MAX_FLIGHT),
                             study_tls.MAX_FLIGHT, initial=hello)

    return study_tls.Client(cert, key, remote, run, send)


def desktop(folder, run):
    """Check native observations and independent grades before accepting closure."""
    import check_joint
    channel = connection(folder, run)
    peer = linked_delivery.DeliveryPeer()
    reply = b'begin'
    count = 0
    for _ in range(254):
        message = channel.exchange(reply)
        if message == b'wait':
            reply = b'poll'
            continue
        label, body = message.split(b' ', 1)
        if label == b'checked':
            check(count == len(KEYS) and len(body) <= 65536)
            root = HERE.parents[1] / 'docs/acceptance/r34-r41/evidence'
            data = check_joint.v.parse(body)
            previous = check_joint.v.parse((root/'edits-kvm.json').read_bytes())
            check(check_joint.review_delivery(root, previous, data) == (4, 2))
            for row, found in zip(peer.finish(), data['controls'], strict=True):
                check(check_joint.v.canonical(row) == check_joint.v.canonical({k: found[k] for k in row}))
            with (folder/'delivery.json').open('xb') as out:
                out.write(body)
            return dict(channel.close(), synthetic=True, frames=count, result_sha256=sha(body))
        check(count < len(KEYS) and label == KEYS[count])
        reply = label + b' ' + peer.exchange(label, body)
        count += 1
        print('Validated synthetic frame', count, flush=True)
    raise ValueError('incomplete preflight')


def main(args):
    folder = args.folder.resolve(strict=True)
    _, key = endpoint.private(folder)
    check(re.fullmatch('[1-9][0-9]{0,18}', args.run))
    if args.side == 'desktop':
        try:
            return desktop(folder, args.run)
        finally:
            key.unlink(missing_ok=True)
    import runner_joint
    link = Delivery(folder, args.run, args.pin)
    try:
        path = folder/'delivery.json'
        with tempfile.TemporaryDirectory(dir=folder) as inputs:
            runner_joint.run(Path(inputs), path, delivery=True, linked=link)
        return link.complete(path.read_bytes())
    finally:
        print('Linked frames', link.count, flush=True)
        link.stop()
        key.unlink(missing_ok=True)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('side', choices=['desktop', 'runner'])
    parser.add_argument('folder', type=Path)
    parser.add_argument('--run', required=True)
    parser.add_argument('--pin')
    opts = parser.parse_args()
    try:
        result = main(opts)
        endpoint.publish(opts.folder/'checked.json', result)
    except Exception as error:
        sys.exit('Linked control stopped ' + type(error).__name__)
