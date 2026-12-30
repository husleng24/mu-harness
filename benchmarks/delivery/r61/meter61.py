"""One R61 slot. The trusted supervisor owns its unique grant and external journal.

All amounts are integer 10^-8 CNY. A known charge is a peak usage estimate,
not a provider invoice. No response, credential or project text is journaled.
"""
from pathlib import Path
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from inference import CALL_MS, TRIAL_MS, MAX_REQUESTS, MODEL, MAX_INPUT, MAX_OUTPUT
from goal import meter, transport
from goal.journal import v
from r58_r60.budget import cost

ORDER = ('D03-M', 'D03-C52', 'D03-C53', 'D06-C53', 'D06-C52', 'D06-M')
TOTAL = 2_000_000_000
SLOT = 333_000_000
HOLD = cost(0, MAX_INPUT, MAX_OUTPUT)
TOOLS = {'read_file', 'apply_edits', 'write_file', 'bash', 'read_job', 'read_evidence'}


class Stopped(RuntimeError):
    """Permanent stop. Inspect external evidence, never resend this slot."""


class Capacity(Stopped):
    """An ordinary limit reached without an unconfirmed charge."""


def _packet(packet):
    v.require(type(packet) is bytes and 0 < len(packet) <= 1048576, 'request bytes')
    limit = meter.request_limit('chat', packet, dict(api_model=MODEL, effort='high',
                                                      max_output=MAX_OUTPUT))
    obj = v.parse(packet)
    tools = obj.get('tools', [])
    v.require(limit == MAX_OUTPUT and type(tools) is list and
              all(type(t) is dict and t.get('type') == 'function' and
                  type(t.get('function')) is dict and t['function'].get('name') in TOOLS
                  for t in tools), 'unexpected variant or service')


_PAIR = {'kind', 'slot', 'turn', 'request_sha256'}
_RESERVE = _PAIR | {'reserved', 'reserved_ms', 'deadline_ms', 'trial_ms', 'model'}
_SETTLE = _PAIR | {'charged', 'response_sha256', 'finish', 'elapsed_ms', 'settled_ms',
                   'hit', 'miss', 'input', 'output'}


def verify(slot, events):
    """Recompute an authenticated prefix, including a possible last unresolved hold."""
    v.require(slot in ORDER and len(set(ORDER)) == len(ORDER) and len(ORDER)*SLOT <= TOTAL,
              'invalid slot or total')
    v.require(type(events) is list and len(events) <= 2*MAX_REQUESTS, 'invalid request count')
    totals = dict(spent=0, held=0, calls=0, hit=0, miss=0, output=0)
    prior_ms = 0
    for i, row in enumerate(events):
        v.require(type(row) is dict and row.get('slot') == slot and v.integer(row.get('turn')) == i//2,
                  'slot or turn')
        v.fingerprint(row.get('request_sha256'))
        if i % 2 == 0:
            v.require(set(row) == _RESERVE and row['kind'] == 'reserve' and row['model'] == MODEL
                      and v.integer(row['reserved']) == HOLD and totals['spent'] + HOLD <= SLOT
                      and (not i or events[i-1]['finish'] == 'tool_calls'), 'invalid reservation')
            at = v.integer(row['reserved_ms'], 1)
            start = v.integer(row['trial_ms'])
            v.require(prior_ms <= start < TRIAL_MS and
                      v.integer(row['deadline_ms']) == at + min(CALL_MS, TRIAL_MS-start),
                      'invalid deadline')
            totals['calls'] += 1
            totals['held'] = HOLD
            continue
        hold = events[i-1]
        v.require(set(row) == _SETTLE and row['kind'] == 'settle'
                  and row['request_sha256'] == hold['request_sha256'], 'mismatched settlement')
        v.fingerprint(row['response_sha256'])
        charge = cost(row['hit'], row['miss'], row['output'])
        v.require(0 < v.integer(row['input']) == row['hit'] + row['miss']
                  and v.integer(row['charged']) == charge <= HOLD, 'invalid charge')
        stamp = v.integer(row['settled_ms'], 1)
        elapsed = v.integer(row['elapsed_ms'])
        prior_ms = hold['trial_ms'] + elapsed
        if row['finish'] != 'unusable':
            v.require(row['finish'] in ('tool_calls', 'stop', 'length') and row['output'] > 0
                      and hold['reserved_ms'] <= stamp < hold['deadline_ms']
                      and elapsed < CALL_MS and prior_ms < TRIAL_MS, 'invalid completion')
        totals['held'] = 0
        totals['spent'] += charge
        for field in ('hit', 'miss', 'output'):
            totals[field] += row[field]
    return totals


class Meter:
    """One-shot delivery of a serial sequence of immutable Chat requests.

    persist(row) must confirm a durable external append for this exact predecessor
    by returning None or True, or raise. The supervisor must reject a duplicate
    first claim even across machines. A failed append never authorizes a retry.
    """

    def __init__(self, slot, persist, key):
        verify(slot, [])
        self._slot, self._persist, self._key = slot, persist, key
        self._start = time.monotonic_ns()
        self._events = []
        self._closed = False
        self._lock = threading.Lock()

    @property
    def events(self):
        return [dict(row) for row in self._events]

    def _append(self, row):
        v.require(len(v.canonical(row).encode()) < 2048, 'event too large')
        verify(self._slot, [*self._events, row])
        # On lost storage acknowledgement retain the maximum possible exposure.
        if row['kind'] == 'reserve':
            self._events.append(row)
        ack = self._persist(dict(row))
        v.require(ack is None or ack is True, 'unconfirmed persistence')
        if row['kind'] == 'settle':
            self._events.append(row)

    def exchange(self, packet, turn):
        """One request, no retry. A successful stop also closes the meter."""
        if not self._lock.acquire(blocking=False):
            raise Stopped('concurrent request')
        try:
            if self._closed:
                raise Stopped('meter closed')
            self._closed = True
            return self._exchange(packet, turn)
        finally:
            self._lock.release()

    def _exchange(self, packet, turn):
        stage = 'preflight'
        try:
            key = self._key
            v.require(type(key) is str and 0 < len(key) < 16384 and key.isascii()
                      and key.isprintable() and ' ' not in key, 'missing credential')
            _packet(packet)
            totals = verify(self._slot, self._events)
            v.require(v.integer(turn) == totals['calls'] and not totals['held'], 'turn mismatch')
            start = time.monotonic_ns()
            trial = (start-self._start)//1_000_000
            if turn >= MAX_REQUESTS or totals['spent'] + HOLD > SLOT or trial >= TRIAL_MS:
                raise Capacity('slot limit')
            timeout = min(CALL_MS, TRIAL_MS-trial)
            at = time.time_ns()//1_000_000
            deadline = at + timeout
            trial_end = self._start+TRIAL_MS*1_000_000
            end = min(start+timeout*1_000_000, trial_end)

            def current(stamp, now):
                return at <= stamp < deadline and start <= now < end

            identity = dict(slot=self._slot, turn=turn, request_sha256=v.sha(packet))
            stage = 'reservation'
            self._append(dict(**identity, kind='reserve', model=MODEL, reserved=HOLD,
                              reserved_ms=at, deadline_ms=deadline, trial_ms=trial))
            v.require(current(time.time_ns()//1_000_000, time.monotonic_ns()), 'expired reservation')
            stage = 'transport'
            status, raw = transport._exchange('/chat/completions', key, packet, deadline)
            v.require(status == 200 and type(raw) is bytes, 'unconfirmed response')
            stage = 'usage'
            reply = v.parse(raw.decode('utf-8'))
            v.require(reply.get('model') == MODEL, 'unexpected model')
            usage = meter.usage('chat', reply)
            charged = cost(usage['hit'], usage['miss'], usage['output'])
            # Settle valid usage even for a truncated, malformed or late choice.
            choices = reply.get('choices')
            choice = choices[0] if type(choices) is list and len(choices) == 1 else None
            message = choice.get('message') if type(choice) is dict else None
            now = time.monotonic_ns()
            stamp = time.time_ns()//1_000_000
            reason = 'unusable'
            if (type(message) is dict and message.get('role') == 'assistant'
                    and reply.get('error') is None and usage['output'] > 0
                    and current(stamp, now)
                    and choice.get('finish_reason') in ('stop', 'tool_calls', 'length')):
                reason = choice['finish_reason']
            stage = 'settlement'
            self._append(dict(**identity, kind='settle', charged=charged, **usage,
                              response_sha256=v.sha(raw), finish=reason, settled_ms=stamp,
                              elapsed_ms=(now-start)//1_000_000))
            stage = 'release'
            v.require(reason != 'unusable', 'invalid completion')
            # A late acknowledgement settles the charge but cannot release actions.
            released_ms, released_ns = time.time_ns()//1_000_000, time.monotonic_ns()
            if reason == 'length' or released_ns >= trial_end:
                raise Capacity('generation or trial limit')
            v.require(current(released_ms, released_ns), 'expired completion')
            self._closed = reason != 'tool_calls'
            return reply
        except Capacity:
            if stage in ('preflight','release'):
                raise
            raise Stopped('exchange stopped at '+stage) from None
        except Exception:
            # Transport and parser exceptions may contain credentials or private text.
            raise Stopped('exchange stopped at '+stage) from None
