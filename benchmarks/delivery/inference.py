"""Serial, one-shot R45/R46 Chat transport for a trusted GitHub Actions driver.

The driver owns admission, isolated project execution, the private directory,
the outer trial deadline and keeping the credential out of child environments.
Use a spawn-safe driver. Never pass the ledger or the key to decision_peer.
"""
import json
import os
from pathlib import Path
import re
import stat
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import meter, transport
from goal.journal import v


MODEL = 'deepseek-flash'
MAX_REQUESTS = 70
MAX_INPUT, MAX_OUTPUT = 1048576, 8192
CALL_MS, TRIAL_MS = 150000, 1800000
# Peak estimate, in units of 10^-8 yuan per token. The reservation assumes
# all input misses the cache. Settlement is an estimate, not an invoice.
RATES = dict(hit=4, miss=200, output=800)
RESERVE = MAX_INPUT * RATES['miss'] + MAX_OUTPUT * RATES['output']


def _runner():
    env = os.environ
    ref, head, run = (env.get('GITHUB_'+k, '') for k in ('REF', 'SHA', 'RUN_ID'))
    v.require(env.get('GITHUB_ACTIONS') == 'true' and env.get('GITHUB_RUN_ATTEMPT') == '1'
              and env.get('RUNNER_ENVIRONMENT') == 'github-hosted'
              and env.get('GITHUB_ACTOR') == 'husleng24' and env.get('GITHUB_EVENT_NAME') == 'push'
              and env.get('GITHUB_REPOSITORY') == 'husleng24/mu-harness'
              and re.fullmatch('refs/heads/bench/r42-live-[0-9]{2}', ref)
              and re.fullmatch('[0-9a-f]{40}', head) and re.fullmatch('[1-9][0-9]*', run),
              'not a delivery study runner')
    event = json.loads(Path(env['GITHUB_EVENT_PATH']).read_bytes())
    v.require(event.get('created') is True and event.get('ref') == ref and event.get('after') == head,
              'not the initial branch push')
    return dict(ref=ref, head=head, run=run)


def _packet(body):
    # Only change the peer's local transport binding. Keep task ordering,
    # message history and tool arguments as emitted by the production adapter.
    v.require(type(body) is dict and body.get('model') == 'local'
              and set(body) <= {'messages', 'model', 'tools', 'tool_choice',
                                'reasoning_effort', 'max_tokens', 'stream'}
              and body.get('reasoning_effort', 'high') == 'high'
              and body.get('max_tokens', MAX_OUTPUT) == MAX_OUTPUT, 'unexpected peer options')
    packet = dict(body, model=MODEL, stream=False, reasoning_effort='high', max_tokens=MAX_OUTPUT)
    raw = json.dumps(packet, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    v.require(len(raw) <= 1048576, 'Chat wire limit')
    meter.request_limit('chat', raw, dict(api_model=MODEL, effort='high', max_output=MAX_OUTPUT))
    return raw


class Stopped(RuntimeError):
    """Stop the trial. Reconcile any unsettled hold before any more work."""


class Meter:
    """One new private ledger per slot. Never resume or retry a prior dispatch.

    events is the latest durable state of each request, excluding all bodies,
    reasoning, headers and credentials. The private JSONL has a reservation
    followed by its settlement. A final reservation alone means unknown cost.
    id counts requests from 1 within slot. reserved and charged are maximum
    and measured peak estimates in 10^-8 yuan. elapsed_ms and trial_ms are
    monotonic call and trial durations. released permits handing a reply to
    the adapter and does not prove consumption or tool execution.
    """

    def __init__(self, path, key, slot):
        v.require(type(slot) is str and re.fullmatch(r'(D(0[1-9]|10)|V(0[1-9]|1[0-5]))-[MSPG]', slot),
                  'unknown slot')
        v.require(type(key) is str and 0 < len(key) < 16384 and key.isascii()
                  and key.isprintable() and ' ' not in key, 'invalid key format')
        self._runner = _runner()
        self._slot, self._key, self._path = slot, key, Path(path)
        self._events = []
        self._lock = threading.Lock()
        self._closed = False
        self._start = time.monotonic_ns()
        folder = self._path.parent.lstat()
        v.require(stat.S_ISDIR(folder.st_mode) and folder.st_uid == os.getuid()
                  and not folder.st_mode & 0o077, 'private ledger directory required')
        fd = os.open(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            self._identity = os.fstat(fd)
            self._size = 0
        finally:
            os.close(fd)
        parent = os.open(self._path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)

    @property
    def events(self):
        return [dict(event) for event in self._events]

    def _append(self, event):
        line = (v.canonical(event) + '\n').encode()
        fd = os.open(self._path, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            v.require(os.path.samestat(self._identity, info) and info.st_nlink == 1
                      and not info.st_mode & 0o077 and info.st_size == self._size,
                      'ledger changed')
            v.require(os.write(fd, line) == len(line), 'incomplete ledger append')
            os.fsync(fd)
            self._size += len(line)
        finally:
            os.close(fd)
        if event['settled']:
            self._events[-1] = event
        else:
            self._events.append(event)

    def invoke(self, body):
        """Return a Chat completion only after settlement. Stop permanently on any error."""
        if not self._lock.acquire(blocking=False):
            raise Stopped('concurrent dispatch')
        try:
            if self._closed or len(self._events) >= MAX_REQUESTS:
                raise Stopped('meter closed or request limit reached')
            self._closed = True
            return self._invoke(body)
        finally:
            self._lock.release()

    def _invoke(self, body):
        stage = 'preflight'
        try:
            raw = _packet(body)
            v.require(_runner() == self._runner, 'runner changed')
            start = time.monotonic_ns()
            left = TRIAL_MS - (start-self._start)//1_000_000
            timeout = min(CALL_MS, left)
            v.require(timeout > 0, 'trial deadline')
            now = time.time_ns() // 1_000_000
            deadline = now + timeout
            pending = dict(**self._runner, slot=self._slot, id=len(self._events)+1, model=MODEL,
                           request_sha256=v.sha(raw), reserved_ms=now, deadline_ms=deadline,
                           reserved=RESERVE, settled=False, charged=None, released=False)
            stage = 'reservation'
            self._append(pending)
            v.require(now <= time.time_ns()//1_000_000 < deadline
                      and time.monotonic_ns() < start + timeout*1_000_000, 'expired reservation')
            stage = 'transport'
            # Reuse only the bounded, non-retrying stdlib HTTPS exchange.
            # No previous study's journal, grant or account is consulted.
            status, wire = transport._exchange('/chat/completions', self._key, raw, deadline)
            if type(status) is int and 100 <= status <= 599 and status != 200:
                stage = f'transport HTTP {status}'
            v.require(status == 200, 'HTTP failure')
            stage = 'usage'
            reply = v.parse(wire.decode('utf-8'))
            v.require(reply.get('model') == MODEL, 'unexpected model')
            usage = meter.usage('chat', reply)
            v.require(usage['input'] > 0, 'missing prompt accounting')
            charged = sum(rate*usage[k] for k, rate in RATES.items())
            # A well-metered truncated reply still costs money. Reconcile
            # first and never release it as a usable decision.
            stage = 'settlement'
            end = time.monotonic_ns()
            stamp = time.time_ns() // 1_000_000
            choices = reply.get('choices')
            choice = choices[0] if type(choices) is list and len(choices) == 1 else None
            message = choice.get('message') if type(choice) is dict else None
            ready = (0 < usage['input'] <= MAX_INPUT and 0 < usage['output'] <= MAX_OUTPUT
                     and now <= stamp < deadline and start <= end < start+timeout*1_000_000
                     and reply.get('error') is None and type(message) is dict
                     and message.get('role') == 'assistant' and choice.get('finish_reason') in ('stop', 'tool_calls'))
            truncated = (type(choice) is dict and choice.get('finish_reason') == 'length'
                         and now <= stamp < deadline and start <= end < start+timeout*1_000_000
                         and 0 < usage['output'] <= MAX_OUTPUT and usage['input'] <= MAX_INPUT)
            self._append(dict(pending, **usage, charged=charged, settled=True, released=ready,
                              truncated=truncated,
                              response_sha256=v.sha(wire), settled_ms=stamp,
                              elapsed_ms=(end-start)//1_000_000, trial_ms=(end-self._start)//1_000_000))
            stage = 'completion'
            v.require(ready, 'unusable reply')
            self._closed = choice['finish_reason'] == 'stop'
            return reply
        except Exception:
            # Transport and parsing errors can contain request or response text.
            raise Stopped('exchange stopped at '+stage) from None
