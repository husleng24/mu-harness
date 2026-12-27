"""One sealed grader pair over the existing study channel. No client or provider."""
from pathlib import Path
from queue import Empty
import re
import sys
import time

import linked_host
from linked_host import check

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'goal'))
import heldout_grade as grader


def encode(spec):
    return grader.v.canonical(spec).encode()


class Calibration(linked_host.Delivery):
    """Receive the reviewed descriptor before any private input is prepared."""
    # Attachment and disk preparation, then two independent 30-minute boots.
    seconds = 300 + 1300 + 2 * 1800
    flights = seconds // 4 + 2

    def __init__(self, folder, run, pin, slot):
        super().__init__(folder, run, pin)
        check(re.fullmatch('[VT][123]', slot))
        self.slot, self.assignment = slot, None

    def handle(self, reply):
        check(not self.failed.is_set() and not self.finished)
        if not self.started.is_set():
            check(reply.startswith(b'calibrate ') and len(reply) <= 10+16384)
            spec = grader.v.parse(reply[10:])
            grader.validate(spec)
            check(spec['slot'] == self.slot and reply[10:] == encode(spec))
            self.assignment = spec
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
