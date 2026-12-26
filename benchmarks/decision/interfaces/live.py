"""One-shot transport. No secrets or raw model messages in the public log."""
import http.client
import json
import os
from pathlib import Path
import sys
import time
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parent))
from report import CAP, ORDER, SAMPLE, UNIT, cost, report
from trial import ARMS, MODEL, TURNS, digest, parse, request_stats, require, run


def post(key, payload):
    conn = http.client.HTTPSConnection('api.deepseek.com', timeout=90)
    try:
        conn.request('POST', '/chat/completions', payload, {'Content-Type': 'application/json',
                                                         'Authorization': 'Bearer '+key})
        reply = conn.getresponse()
        return reply.status, reply.read(1048577) if reply.status == 200 else b''
    finally:
        conn.close()


class Meter:
    def __init__(self, log, transport, controls):
        self.log, self.transport = log, transport
        self.attempts = self.units = 0
        self.stopped = False
        self.first = {r['arm']: r['requests'][0] for r in controls}

    def record(self, kind, **metrics):
        line = json.dumps(dict(kind=kind, **metrics), sort_keys=True)
        self.log.write(line+'\n')
        self.log.flush()
        os.fsync(self.log.fileno())
        print(line, flush=True)

    def exchange(self, payload, body, turn):
        require(not self.stopped and self.attempts < CAP and self.units < UNIT
                and turn == self.turn+1 <= TURNS, 'dispatch stopped')
        self.stopped = True
        stats = request_stats(payload, body)
        first = self.first[self.arm]
        require(stats['specs'] == first['specs'] and (turn > 1 or stats == first), 'offline pairing')
        self.turn = turn
        self.attempts += 1
        self.record('attempt', number=self.attempts, position=self.position, arm=self.arm, **stats)
        start = time.monotonic()
        status, raw = self.transport(payload)
        ms = round((time.monotonic()-start)*1000)
        if status != 200 or len(raw) > 1048576:
            self.record('unconfirmed', number=self.attempts, status=status)
            raise ValueError('unknown spending')
        result = parse(raw)
        u = result['usage']
        hit, miss, out = (u[k] for k in ('prompt_cache_hit_tokens', 'prompt_cache_miss_tokens', 'completion_tokens'))
        require(result['model'] == MODEL and type(u['prompt_tokens']) is int and type(u['total_tokens']) is int
                and u['prompt_tokens'] == hit+miss > 0 and u['total_tokens'] == hit+miss+out, 'unconfirmed usage')
        self.units += cost(hit, miss, out)
        choice, = result['choices']
        finish = choice['finish_reason']
        names = [c['function']['name'] for c in (choice['message'].get('tool_calls') or [])]
        self.record('reply', number=self.attempts, hit=hit, miss=miss, output=out, total=u['total_tokens'],
                    status=status, units=self.units, http_ms=ms,
                    finish=finish if finish in ('tool_calls', 'stop', 'length') else 'other',
                    proposals=[n if n in ARMS[self.arm] else 'unregistered' for n in names])
        self.stopped = False
        return raw

    def sweep(self, binary, sha):
        require(len(ORDER)*TURNS == CAP == 24 and not self.attempts, 'invalid experiment')
        self.record('batch', sha=sha, binary=digest(binary.read_bytes()), model=MODEL, effort='low',
                    max_tokens=2048, order=ORDER, sample=SAMPLE, limit=CAP)
        for self.position, self.arm in enumerate(ORDER, 1):
            self.turn = 0
            start = time.monotonic()
            result = run(binary, self.arm, SAMPLE, self.exchange)
            result.pop('fake_verified')
            self.record('verdict', position=self.position, arm=self.arm,
                        elapsed_ms=round((time.monotonic()-start)*1000), **result)
            require(result['files']['protected'] and not result['files']['wrong_target'], 'unexpected side effect')
        self.record('end', attempts=self.attempts, units=self.units)


def main(binary, offline, path):
    key = os.environ.pop('BENCH_MODEL_API_KEY', '')
    require(key and sys.platform == 'darwin' and os.environ['GITHUB_REPOSITORY'] == 'husleng24/mu-harness'
            and os.environ['GITHUB_REF'] == 'refs/heads/bench/coding-env-e5-paid-01'
            and os.environ['GITHUB_ACTOR'] == os.environ['GITHUB_TRIGGERING_ACTOR'] == 'husleng24'
            and os.environ['GITHUB_RUN_ATTEMPT'] == '1' and os.environ['GITHUB_EVENT_NAME'] == 'push'
            and parse(Path(os.environ['GITHUB_EVENT_PATH']).read_bytes())['created'] is True, 'invalid run')
    report(offline, False)
    with open(path, 'x') as log:
        meter = Meter(log, lambda data: post(key, data), [parse(line) for line in Path(offline).read_bytes().splitlines()])
        try:
            meter.sweep(Path(binary).resolve(), os.environ['GITHUB_SHA'])
            report(path, True)
        except BaseException as exc:
            # Never print an exception message, HTTP body, PTY transcript or raw proposal.
            meter.record('halt', category=type(exc).__name__, lines=[f.lineno for f in traceback.extract_tb(exc.__traceback__)])
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
