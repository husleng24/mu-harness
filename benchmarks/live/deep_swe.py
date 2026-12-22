"""One isolated DeepSWE trial after fresh verifier and transport checks."""
import json
import os
from pathlib import Path
import sys

# The paid entry runs under /usr/bin/python3 -I, outside the Harbor venv.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner
from preflight import synthetic

CLIENT = 'mu-long'
REPOSITORY = 'husleng24/mu-harness'
REF = 'refs/heads/bench/long-deepseek-01'
RESULTS = Path('results')


def verify_controls(task, rows):
    checksum, f2p, p2p = runner.DEEP_SWE[task]
    if len(rows) != 2:
        raise ValueError('missing or extra controls')
    for reward, (row, name) in enumerate(zip(rows, ('nop', 'oracle'))):
        scores = row['rewards']
        if (row['task'] != 'datacurve/' + task or row['checksum'] != checksum or not row['valid']
                or row['agent'] != name or scores['reward'] != reward or scores['p2p_total'] != p2p
                or scores['p2p_passed'] != p2p or scores['f2p_total'] != f2p or scores['f2p_passed'] != reward * f2p):
            raise ValueError('unexpected control or test count')


def preflight_ok(task, row):
    return (not row['error'] and row['task'] == task and row['checksum'] == runner.DEEP_SWE[task][0]
            and row['client'] == CLIENT and row['sample'] == 0 and row['reward'] == 0
            and row.get('delivery') in ('clean', 'pending')
            and row.get('tracked_final') in ('clean', 'pending')
            and row['f2p_passed'] == 0 and row['p2p_passed'] == runner.DEEP_SWE[task][2]
            and row['stop'] == 'complete' and row['dispatch_limit'] == 256 and row['dispatches'] == 2
            and row['outcomes'] == ['ok'] and len(row['events']) == 2 and row['events'][1]['reasoning_replays'] == 1
            and row['events'][1]['observations'] == 1 and runner.finished(row)
            and all(e.get('tracked_before') == row['tracked_final'] and runner.metered(e, CLIENT)
                    for e in row['events']))


def permitted(env, event):
    return (env.get('GITHUB_ACTIONS') == 'true' and env.get('GITHUB_RUN_ATTEMPT') == '1'
            and env.get('GITHUB_EVENT_NAME') == 'push' and event.get('created') is True
            and env.get('GITHUB_REF') == event.get('ref') == REF
            and env.get('GITHUB_REPOSITORY') == REPOSITORY and env.get('GITHUB_ACTOR') == 'husleng24')


def completed(row, *, prior_units=0):
    events = row['events']
    threshold = min(runner.TRIAL_UNITS, runner.STUDY_UNITS - prior_units)
    if (row['error'] or not events or len(events) > runner.request_limit(CLIENT)
            or not all(runner.metered(e, CLIENT) for e in events)
            or runner.peak_units(events[:-1]) >= threshold):
        return False
    # A price stop closes the transport before a terminal worker packet.
    if row['stop'] == 'cost_budget':
        terminal = (*runner.WORKER_COUNTS, 'outcomes', 'process_streams', 'chat_error')
        return runner.peak_units(events) >= threshold and not any(k in row for k in terminal)
    return (row.get('dispatch_limit') == 256 and row.get('dispatches') == len(events)
            and 0 < row.get('steps', 0) <= runner.step_limit(CLIENT) and runner.finished(row)
            and row.get('chat_error') in ('none', 'length', 'output_capacity', 'action_limit'))


def main():
    mode, task = sys.argv[1:]
    key = os.environ.pop('BENCH_MODEL_API_KEY', None)
    if mode not in ('preflight', 'paid') or task not in runner.DEEP_SWE:
        raise SystemExit('invalid selection')
    verify_controls(task, [json.loads(r) for r in (RESULTS / 'trials.jsonl').read_text().splitlines()])
    probe = RESULTS / 'preflight.json'
    if mode == 'preflight':
        if key is not None:
            raise SystemExit('preflight must not receive a key')
        with probe.open('x') as out:
            row = runner.run_trial(task, 0, CLIENT, synthetic)
            row.pop('peak_cny', None)
            json.dump(row, out)
        if not preflight_ok(task, row):
            print('Preflight failed', row.get('stage'), row['error'], row['stop'], len(row['events']))
            raise SystemExit('transport or independent verifier check failed')
        return
    if not permitted(os.environ, json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())):
        raise SystemExit('not the authorized one-shot push')
    if not preflight_ok(task, json.loads(probe.read_text())):
        raise SystemExit('failed preflight')
    if not key or not key.strip() or not key.isascii() or not key.isprintable():
        raise SystemExit('missing or invalid secret format')
    with (RESULTS / 'paid.json').open('x') as out:
        row = runner.run_trial(task, 1, CLIENT, lambda payload: runner.post(key.strip(), payload, CLIENT))
        row['valid'] = completed(row)
        json.dump(row, out)
    print(task, 'reward', row['reward'], 'stop', row['stop'], 'error', row['error'],
          'attempts', len(row['events']), 'peak CNY estimate', row.get('peak_cny'), flush=True)
    if not row['valid']:
        raise SystemExit('stopped on service, integration, metering or verifier failure')


if __name__ == '__main__':
    main()
