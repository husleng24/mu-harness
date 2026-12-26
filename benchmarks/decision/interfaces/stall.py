"""No-key transport fault injection. Never invoke an HTTP client or accept a partial sweep."""
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from live import Meter
from report import paid_trials, report
from trial import parse, require


def simulate(binary, controls, path):
    report(controls, False)
    rows = [parse(line) for line in Path(controls).read_bytes().splitlines()]
    with open(path, 'x') as log:
        def unresponsive(payload):
            # The CLI is blocked in its private transport. No response or usage
            # is returned. Only the enclosing step is responsible for stopping it.
            meter.record('synthetic_sink', started=int(time.time()), size=len(payload))
            time.sleep(300)
            meter.record('watchdog_missing')
            raise RuntimeError('step did not stop')

        meter = Meter(log, unresponsive, rows)
        meter.record('offline_fault', paid=False, sha=os.environ['GITHUB_SHA'])
        meter.sweep(Path(binary).resolve(), os.environ['GITHUB_SHA'])


def inspect(controls, path, outcome):
    fault, batch, attempt, sink = [parse(line) for line in Path(path).read_bytes().splitlines()]
    require(fault == dict(kind='offline_fault', paid=False, sha=os.environ['GITHUB_SHA']), 'not a fault control')
    require(batch['kind'] == 'batch' and batch['sha'] == fault['sha'], 'wrong source')
    first = parse(Path(controls).read_bytes().splitlines()[0])['requests'][0]
    require(attempt == dict(kind='attempt', arm='bash', position=1, number=1, **first), 'wrong attempt')
    require(sink['kind'] == 'synthetic_sink' and sink['size'] == attempt['request_bytes'], 'no sink observation')
    elapsed = int(time.time())-sink['started']
    require(outcome in ('failure', 'cancelled') and 45 <= elapsed < 180, 'unexpected step termination')
    # No partial batch may be promoted to an accepted comparison or a zero cost.
    try:
        list(paid_trials(iter([batch, attempt])))
    except RuntimeError as error:
        if not isinstance(error.__cause__, StopIteration):
            raise
        print(f'Offline control: after {elapsed}s, one synthetic attempt, no reply, usage unknown; ranking refused.')
        return
    raise AssertionError('partial results accepted')


if __name__ == '__main__':
    require(not os.getenv('BENCH_MODEL_API_KEY'), 'requires a credential-free step')
    {'simulate': simulate, 'inspect': inspect}[sys.argv[1]](*sys.argv[2:])
