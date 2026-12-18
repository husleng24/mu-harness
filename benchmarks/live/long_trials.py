"""One metered smoke trial per clean runner, after verifier and transport controls."""
import hashlib
import json
import os
from pathlib import Path
import sys

# The paid entry runs under /usr/bin/python3 -I, outside the Harbor venv.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner
from preflight import synthetic

REPOSITORY = 'husleng24/mu-harness'
REF = 'refs/heads/bench/agent-meter-01'
RESULTS = Path('results')


def plan():
    # Reuse the six pinned checkouts. Keep the transport's task digests
    # separate from the Docker image digests used by the control runner.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'harbor'))
    import smoke
    jobs = smoke.plan('controls')
    if (len(jobs) != 6 or {j['task'] for j in jobs} != runner.TERMINAL_21.keys() | runner.DEEP_SWE.keys()
            or len(runner.LONG) != 2):
        raise ValueError('unexpected smoke set')
    return [dict(job, client=client) for i, job in enumerate(jobs)
            for client in (reversed(runner.LONG) if i % 2 else runner.LONG)]


def verify_controls(task, rows):
    deep = task in runner.DEEP_SWE
    if deep:
        checksum, f2p, p2p = runner.DEEP_SWE[task]
    else:
        checksum = runner.TERMINAL_21[task]
    if len(rows) != 2:
        raise ValueError('missing or extra controls')
    for reward, (row, name) in enumerate(zip(rows, ('nop', 'oracle'))):
        scores = row['rewards']
        if (row['task'] != ('datacurve/' if deep else 'terminal-bench/') + task
                or row['checksum'] != checksum or not row['valid']
                or row['agent'] != name or scores['reward'] != reward):
            raise ValueError('unexpected verifier control')
        if deep and (scores['p2p_total'] != p2p or scores['p2p_passed'] != p2p
                     or scores['f2p_total'] != f2p or scores['f2p_passed'] != reward * f2p):
            raise ValueError('unexpected control test counts')


def preflight_ok(task, client, row):
    if task in runner.DEEP_SWE:
        checksum, _, existing = runner.DEEP_SWE[task]
        if (row.get('delivery') not in ('clean', 'pending') or row.get('f2p_passed') != 0
                or row.get('p2p_passed') != existing):
            return False
    else:
        checksum = runner.TERMINAL_21[task]
    events = row['events']
    return (not row['error'] and row['task'] == task and row['checksum'] == checksum
            and row['client'] == client and row['sample'] == 0 and row['reward'] == 0
            and row['stop'] == 'complete' and row['dispatch_limit'] == 256 and row['dispatches'] == 2
            and row['outcomes'] == ['ok'] and len(events) == 2 and events[1]['reasoning_replays'] == 1
            and events[1]['observations'] == 1 and runner.finished(row)
            and all(runner.metered(e, client) for e in events))


def permitted(env, event):
    return (env.get('GITHUB_ACTIONS') == 'true' and env.get('GITHUB_RUN_ATTEMPT') == '1'
            and env.get('GITHUB_EVENT_NAME') == 'push' and event.get('created') is True
            and env.get('GITHUB_REF') == event.get('ref') == REF
            and env.get('GITHUB_REPOSITORY') == REPOSITORY and env.get('GITHUB_ACTOR') == 'husleng24')


def completed(row):
    events, client = row['events'], row['client']
    if (row['error'] or client not in runner.LONG or not events or len(events) > runner.request_limit(client)
            or not all(runner.metered(e, client) for e in events)
            or runner.peak_cny(events[:-1]) >= 10):
        return False
    # A price stop closes the transport before a terminal worker packet.
    if row['stop'] == 'cost_budget':
        return runner.peak_cny(events) >= 10
    return (row.get('dispatch_limit') == 256 and row.get('dispatches') == len(events)
            and 0 < row.get('steps', 0) <= 768 and runner.finished(row)
            and row.get('chat_error') in ('none', 'length', 'output_capacity', 'action_limit'))


def checked_transport(key, client, digest):
    """Refuse a changed first request before it can leave the runner."""
    first = True

    def send(payload):
        nonlocal first
        if first and hashlib.sha256(payload).hexdigest() != digest:
            raise ValueError('initial request changed after preflight')
        first = False
        return runner.post(key, payload, client)

    return send


def main():
    key = os.environ.pop('BENCH_MODEL_API_KEY', None)
    if sys.argv[1:] == ['plan'] and key is None:
        print(json.dumps(dict(include=plan())))
        return
    mode, task, client = sys.argv[1:]
    if (mode not in ('preflight', 'paid') or client not in runner.LONG
            or task not in runner.DEEP_SWE and task not in runner.TERMINAL_21):
        raise SystemExit('invalid selection')
    verify_controls(task, [json.loads(r) for r in (RESULTS / 'trials.jsonl').read_text().splitlines()])
    probe = RESULTS / 'preflight.json'
    if mode == 'preflight':
        if key is not None:
            raise SystemExit('preflight must not receive a key')
        with probe.open('x') as out:
            row = runner.run_trial(task, 0, client, synthetic)
            row.pop('peak_cny', None)
            json.dump(row, out)
        if not preflight_ok(task, client, row):
            print('Preflight failed', row.get('stage'), row['error'], row['stop'], len(row['events']))
            raise SystemExit('transport or independent verifier check failed')
        return
    if not permitted(os.environ, json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())):
        raise SystemExit('not the authorized one-shot push')
    preflight = json.loads(probe.read_text())
    if not preflight_ok(task, client, preflight):
        raise SystemExit('failed preflight')
    if not key or not key.strip() or not key.isascii() or not key.isprintable():
        raise SystemExit('missing or invalid secret format')
    send = checked_transport(key.strip(), client, preflight['events'][0]['initial_sha256'])
    with (RESULTS / 'paid.json').open('x') as out:
        row = runner.run_trial(task, 1, client, send)
        row['valid'] = completed(row)
        json.dump(row, out)
    print(task, client, 'reward', row['reward'], 'stop', row['stop'], 'error', row['error'],
          'attempts', len(row['events']), 'peak CNY estimate', row.get('peak_cny'), flush=True)
    if not row['valid']:
        raise SystemExit('stopped on service, integration, metering or verifier failure')


if __name__ == '__main__':
    main()
