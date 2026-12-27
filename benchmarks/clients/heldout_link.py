"""One sealed grader pair over the existing study channel. No client or provider."""
import argparse
import os
from pathlib import Path
from queue import Empty
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import linked_host
from linked_host import check

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'goal'))
import heldout_grade as grader


def encode(spec):
    return grader.v.canonical(spec).encode()


def assigned(raw, slot):
    """Validate one canonical descriptor before exposing it to any downloader."""
    check(0 < len(raw) <= 16384)
    spec = grader.v.parse(raw)
    grader.validate(spec)
    check(spec['slot'] == slot and raw == encode(spec))
    return spec


class Calibration(linked_host.Delivery):
    """Receive the reviewed descriptor before any private input is prepared."""
    # Attachment and disk preparation, then two independent 30-minute boots.
    seconds = 300 + 1300 + 2 * 1800
    flights = seconds // 4 + 2

    def __init__(self, folder, run, pin, slot):
        super().__init__(folder, run, pin)
        check(re.fullmatch('[VT][123]', slot) and re.fullmatch('[1-9][0-9]{0,18}', run)
              and re.fullmatch('[0-9a-f]{64}', pin))
        self.slot, self.assignment = slot, None

    def handle(self, reply):
        check(not self.failed.is_set() and not self.finished)
        if not self.started.is_set():
            check(reply.startswith(b'calibrate '))
            self.assignment = assigned(reply[10:], self.slot)
            self.started.set()
        else:
            check(reply == b'poll')
        try:
            raw = self.outgoing.get(timeout=4)
        except Empty:
            check(not self.failed.is_set())
            return b'wait'
        check(not self.failed.is_set() and 0 < len(raw) <= 65536)
        self.finished = True
        return b'checked '+raw

    def measure(self, prepare_and_grade):
        """Return only the public TLS receipt after one private, cleanly closed measurement."""
        try:
            self._attach()
            raw = prepare_and_grade(self.assignment)
            check(not self.failed.is_set() and type(raw) is bytes and 0 < len(raw) <= 65536)
            self.outgoing.put_nowait(raw)
            self.thread.join(40)
            check(self.finished and self.proof and not self.failed.is_set())
            return self.proof
        finally:
            self.stop()


def calibrate(channel, spec):
    """The Mac supplies a single released assignment and independently checks the private result."""
    grader.validate(spec)
    raw = encode(spec)
    check(len(raw) <= 16384)
    end = time.monotonic()+Calibration.seconds
    reply = channel.exchange(b'calibrate '+raw)
    while reply == b'wait' and time.monotonic() < end:
        reply = channel.exchange(b'poll')
    check(reply.startswith(b'checked ') and 0 < len(reply)-8 <= 65536)
    return reply[8:], channel.close()


def run(control, *, prepared=None):
    """Start the reviewed calibration on a disposable KVM runner. Publish only the TLS receipt."""
    import runner_probe as runner_holdout

    folder = control.folder
    endpoint = linked_host.endpoint
    _, key = endpoint.private(folder)
    try:
        runner_holdout.require_guest()
        receipt = control.measure(lambda spec: runner_holdout.measure(folder, spec, prepared=prepared))
        pins = ('client_sha256', 'server_sha256', 'transcript_sha256')
        check(set(receipt) == {'run', 'exchanges', 'tls', *pins} and receipt['run'] == control.run
              and receipt['tls'] == 'TLSv1.3' and receipt['client_sha256'] != receipt['server_sha256']
              and 1 <= grader.v.integer(receipt['exchanges']) <= control.flights)
        for field in pins:
            grader.v.fingerprint(receipt[field])
    finally:
        key.unlink(missing_ok=True)
    endpoint.publish(folder/'checked.json', receipt)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--prepared', type=Path)
    parser.add_argument('--run', required=True)
    parser.add_argument('--pin', required=True)
    parser.add_argument('--slot', required=True)
    args = parser.parse_args()
    try:
        run(Calibration(args.folder.resolve(strict=True), args.run, args.pin, args.slot), prepared=args.prepared)
    except Exception as error:
        sys.exit('Calibration stopped '+type(error).__name__)
