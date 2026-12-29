"""One authenticated R67–R71 job. No dispatch policy, client commands or model credentials."""
from contextlib import contextmanager
import json
from pathlib import Path
from queue import Empty, Queue
import re
import sys
from threading import Event, Thread
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'clients'))
import channel_test as endpoint
import study_tls as tls


identity = endpoint.identity
# One canonical 192 MiB case envelope, one bounded approval diff and one
# local verifier artifact, each transferred in order over the existing TLS peer.
BLOCK = 1024*1024
BUNDLE = 192*BLOCK
DIFF = 64*BLOCK
RECEIPT = 16*BLOCK
PROBE = b'R67 synthetic transport control'
CONTROL = bytes(range(256))*1024
WAIT = b'wait'
DONE = b'closed'
POLL = b'poll'
SECONDS = 5*3600
POLL_SECONDS = 4
IDLE_SECONDS = 300


def _check(ok):
    if not ok:
        raise ValueError('R67 link stopped')


def _part(index):
    return b'part %d' % index


def _header(data, limit):
    _check(type(data) is bytes and 0 < len(data) <= limit)
    return b'%d %s' % (len(data), endpoint.sha(data).encode())


def _receive(header, limit, fetch):
    _check(re.fullmatch(rb'[1-9][0-9]{0,8} [0-9a-f]{64}', header))
    length = int(header.split()[0])
    _check(length <= limit)
    blob = bytearray()
    for index in range((length+BLOCK-1)//BLOCK):
        data = fetch(_part(index))
        _check(type(data) is bytes and len(data) == min(BLOCK, length-len(blob)))
        blob.extend(data)
    result = bytes(blob)
    _check(_header(result, limit) == header)
    return result


def _send(data, send, token):
    for index, start in enumerate(range(0, len(data), BLOCK)):
        _check(token == _part(index))
        token = send(data[start:start+BLOCK])
    return token


def _vote(data, previous):
    _check(type(data) is dict and data.keys() == {'item', 'digest'}
           and type(data['digest']) is str and re.fullmatch('[0-9a-f]{64}', data['digest']))
    item = data['item']
    _check(type(item) is dict and item.keys() == {'request', 'model', 'action', 'tool', 'args'}
           and all(type(item[k]) is int and item[k] > 0 for k in ('request', 'model', 'action'))
           and item['request'] > previous and type(item['args']) is dict
           and type(item['tool']) is str and re.fullmatch(r'[a-z_][a-z0-9_]{0,63}', item['tool']))
    packed = json.dumps(data, separators=(',', ':'), sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    _check(len(packed) <= BLOCK)
    return packed


def _decision(value):
    _check(type(value) is bool)
    return b'yes' if value else b'no'


class Session:
    """One trusted worker's supervised exchanges, valid only until it returns."""

    def __init__(self, kind, ask):
        self._ask = ask
        self._state = kind
        self._models = self._last_vote = self._votes = 0

    @contextmanager
    def _once(self, expected, target='running'):
        current, self._state = self._state, 'failed'
        _check(current == expected)
        yield
        self._state = target

    def admit(self, launch):
        with self._once('trial'):
            _check(type(launch) is bytes and 0 < len(launch) <= BLOCK)
            _check(self._ask(b'launch '+launch) == b'yes')
            return True

    def exchange(self, seq, body):
        with self._once('running'):
            _check(type(seq) is int and seq == self._models+1 <= 70 and type(body) is bytes and 0 < len(body) <= BLOCK)
            self._models = seq
            result = self._ask(b'model %d ' % seq + body)
            _check(0 < len(result) <= BLOCK)
            return 200, result

    def authorize(self, item, digest):
        with self._once('running'):
            _check(self._models and self._votes < 70*8)
            raw = _vote(dict(item=item, digest=digest), self._last_vote)
            self._last_vote = item['request']
            self._votes += 1
            result = self._ask(b'vote '+raw)
            _check(result in (b'yes', b'no'))
            return result == b'yes'

    def export(self, diff):
        with self._once('running', 'exported'):
            _check(self._models)
            result = _send(diff, self._ask, self._ask(b'export '+_header(diff, DIFF)))
            _check(result in (b'yes', b'no'))
            return result == b'yes'

    def grading_input(self, receipt):
        """After client teardown only. No further actions may follow this private receipt."""
        previous = self._state
        with self._once(previous, 'grading'):
            _check(previous in ('running', 'exported') and self._models)
            header = _send(receipt, self._ask, self._ask(b'closed-client '+_header(receipt, RECEIPT)))
            return _receive(header, BUNDLE, self._ask)

    def _close(self):
        state, self._state = self._state, 'closed'
        _check(state == 'calibrate' or (state in ('running', 'exported', 'grading') and self._models))


class _Relay:
    """Keep the existing HTTP endpoint responsive while the disposable worker runs."""
    seconds = SECONDS
    # Worst case is 36 serial calibration packages, all receipts and idle polls.
    flights = 36*(BUNDLE//BLOCK + RECEIPT//BLOCK + 4) + SECONDS//POLL_SECONDS + 8

    def __init__(self):
        self.failed = Event()
        self.finished = self.started = self.pending = False
        self._out, self._in = Queue(1), Queue(1)
        start = time.monotonic()
        self._end, self._idle = start+SECONDS, start+IDLE_SECONDS

    def _active(self):
        _check(not self.failed.is_set() and time.monotonic() < min(self._end, self._idle))

    def handle(self, reply):
        self._active()
        _check(not self.finished)
        self._idle = time.monotonic()+IDLE_SECONDS
        if not self.started:
            _check(reply == PROBE)
            self.started = True
            return CONTROL
        if self.pending:
            self._in.put_nowait(reply)
            self.pending = False
        else:
            _check(reply == POLL)
        try:
            question = self._out.get(timeout=POLL_SECONDS)
        except Empty:
            self._active()
            return WAIT
        self.finished = question == DONE
        self.pending = not self.finished
        return question

    def _ask(self, body):
        self._active()
        self._out.put_nowait(body)
        while True:
            self._active()
            try:
                return self._in.get(timeout=0.25)
            except Empty:
                continue

    def run(self, worker, count):
        try:
            _check(type(count) is int and 1 <= count <= 36)
            seen = set()
            for index in range(count):
                header = self._ask(b'open %d %d' % (index, count))
                kind, meta = header.split(b' ', 1)
                _check(kind == b'calibrate' or (count == 1 and kind == b'trial'))
                _check(meta not in seen)
                seen.add(meta)
                data = _receive(meta, BUNDLE, self._ask)
                session = Session(kind.decode(), self._ask)
                try:
                    receipt = worker(kind.decode(), data, session)
                except BaseException:
                    session._state = 'closed'
                    raise
                finally:
                    del data
                session._close()
                sent = _send(receipt, self._ask, self._ask(b'receipt '+_header(receipt, RECEIPT)))
                _check(sent == b'received')
            self._out.put_nowait(DONE)
        except BaseException:
            self.failed.set()
            raise


def runner(folder, run, pin, worker, *, count=1):
    """Serve a single-use approved job. Return only its transport closure proof.

    worker(kind, bundle, session) validates one assignment and returns receipt
    bytes after independent cleanup. A batch is calibration-only. The caller
    supervises worker deadlines and owns cleanup of all private job files.
    """
    _check(type(count) is int and 1 <= count <= 36 and callable(worker) and
           re.fullmatch(r'[1-9][0-9]{0,19}', run) and re.fullmatch(r'[a-f0-9]{64}', pin))
    cert, key = endpoint.private(folder)
    _check(not cert.is_symlink() and not key.is_symlink() and not cert.exists() and not key.exists())
    relay = _Relay()
    proofs = []

    def serve():
        try:
            proofs.append(endpoint.serve(folder, run, pin, delivery=relay))
        except Exception:
            relay.failed.set()

    thread = Thread(target=serve)
    thread.start()
    try:
        relay.run(worker, count)
        thread.join(timeout=45)
        _check(not thread.is_alive() and not relay.failed.is_set() and relay.finished and len(proofs) == 1)
        return proofs[0]
    finally:
        relay.failed.set()
        thread.join()
        key.unlink(missing_ok=True)


def _trial(next_record, first, admit, exchange, authorize, export, grader):
    _check(first.startswith(b'launch ') and 0 < len(first)-7 <= BLOCK)
    decision = _decision(admit(first[7:]))
    current = next_record(decision)
    _check(decision == b'yes')
    models = last = votes = 0
    while True:
        kind, data = current.split(b' ', 1)
        if kind == b'model':
            models += 1
            ordinal, body = data.split(b' ', 1)
            _check(models <= 70 and ordinal == b'%d' % models and 0 < len(body) <= BLOCK)
            raw = exchange(models, body)
            _check(type(raw) is bytes and 0 < len(raw) <= BLOCK)
            current = next_record(raw)
        elif kind == b'vote':
            _check(models and votes < 70*8 and 0 < len(data) <= BLOCK)
            review = json.loads(data)
            _check(_vote(review, last) == data)
            last = review['item']['request']
            votes += 1
            current = next_record(_decision(authorize(review['item'], review['digest'])))
        elif kind == b'export':
            _check(models)
            diff = _receive(data, DIFF, next_record)
            current = next_record(_decision(export(diff)))
            break
        else:
            _check(models and kind in (b'receipt', b'closed-client'))
            break
    if grader is not None:
        _check(current.startswith(b'closed-client '))
        receipt = _receive(current[len(b'closed-client '):], RECEIPT, next_record)
        control = grader(receipt)
        current = _send(control, next_record, next_record(_header(control, BUNDLE)))
    return current


def _run(channel, kind, bundles, *, admit=None, exchange=None, authorize=None, export=None, grader=None):
    count = len(bundles)
    _check(grader is None or (kind == 'trial' and callable(grader)))
    _check(1 <= count <= 36 and (kind == 'calibrate' or (kind == 'trial' and count == 1
           and all(callable(fn) for fn in (admit, exchange, authorize, export)))))
    end = time.monotonic()+SECONDS

    def next_record(reply):
        # The next poll carries no application payload and cannot repeat the
        # preceding model call or decision. Lost TLS frames end this attempt.
        while time.monotonic() < end:
            request = channel.exchange(reply)
            if request != WAIT:
                return request
            reply = POLL
        raise TimeoutError('R67 link expired')

    _check(channel.exchange(PROBE) == CONTROL)
    current = next_record(POLL)
    seen, receipts = set(), []
    for index, source in enumerate(bundles):
        _check(current == b'open %d %d' % (index, count))
        data = source() if callable(source) else source
        header = _header(data, BUNDLE)
        _check(header not in seen)
        seen.add(header)
        current = _send(data, next_record, next_record(kind.encode()+b' '+header))
        del data
        if kind == 'trial':
            current = _trial(next_record, current, admit, exchange, authorize, export, grader)
        _check(current.startswith(b'receipt '))
        receipts.append(_receive(current[8:], RECEIPT, next_record))
        current = next_record(b'received')
    _check(current == DONE)
    return receipts, channel.close()


def _desktop(folder, run, kind, bundles, **callbacks):
    # Use only the reviewed ready artifact from this exact job. Consume the
    # short-lived local identity on every exit, even before first dispatch.
    from linked_host import connection
    _, key = endpoint.private(folder)
    try:
        return _run(connection(folder, run), kind, bundles, **callbacks)
    finally:
        key.unlink(missing_ok=True)


def desktop(folder, run, kind, bundle, **callbacks):
    """One independently authorized package. Return private receipt bytes and the public TLS proof."""
    receipts, proof = _desktop(folder, run, kind, [bundle], **callbacks)
    return receipts[0], proof


def calibrations(folder, run, bundles):
    """One ordered list of distinct calibration bytes or lazy, one-shot readers. No model traffic."""
    return _desktop(folder, run, 'calibrate', bundles)
