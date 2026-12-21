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
REF = 'refs/heads/bench/long-70-deepseek-03'
# Five positions were spent in runs 50766058484 and 50768133353. Only b_eicrud was skipped.
START = (5, 451, 739889072)
RESULTS = Path('results')
SLOTS = [(letter + '_' + task.split('-')[0], task, mode)
         for letter, mode in (('a', 'decision'), ('b', 'checkpoint')) for task in runner.DEEP_SWE]


def schedule(job, task, ledger):
    """Only the next job may use its predecessor's accumulated requests and peak units."""
    parts = ledger.split(',')
    if len(parts) != 3 or not all(0 < len(p) <= 12 and p.isascii() and p.isdigit() for p in parts):
        raise ValueError('missing cumulative ledger')
    index, calls, units = map(int, parts)
    if (not START[0] <= index < len(SLOTS) or SLOTS[index][:2] != (job, task)
            or (index == START[0] and (index, calls, units) != START)
            or not index-START[0] <= calls-START[1] <= (index-START[0])*256
            or not START[2] <= units < runner.STUDY_UNITS):
        raise ValueError('unexpected assignment or spent budget')
    return index, calls, units, SLOTS[index][2]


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
        return runner.peak_units(events) >= threshold
    return (row.get('dispatch_limit') == 256 and row.get('dispatches') == len(events)
            and 0 < row.get('steps', 0) <= 768 and runner.finished(row)
            and row.get('chat_error') in ('none', 'length', 'output_capacity', 'action_limit'))


def local_resource_stop(row, prior_units):
    """A terminal session resource failure consumes its slot, never a valid run."""
    events = row['events']
    return (row.get('error') is None and row['stop'] == 'host' and row.get('finish') == -1
            and row.get('session_error') == 1 and row.get('host_error') == 7 and row.get('chat_error') == 'none'
            and row.get('dispatch_limit') == 256 and row.get('dispatches') == len(events)
            and 0 < len(events) <= 256 and row.get('summary_dispatches') == 0
            and all(row.get(k) == 0 for k in ('cleanup_failed', 'tool_cleanup', 'observation_missing'))
            and all(runner.metered(e, CLIENT) and e.get('finish') == 'tool_calls' and
                    1 <= len(e.get('tools', ())) <= runner.CHAT_MAX_ACTIONS for e in events)
            and row.get('proposed') == row.get('observations') == sum(len(e['tools']) for e in events)
            and row.get('steps') == len(events) + row['observations'] + 1 <= 768
            and runner.peak_units(events[:-1]) < min(runner.TRIAL_UNITS, runner.STUDY_UNITS-prior_units))


def main():
    mode, task = sys.argv[1:]
    key = os.environ.pop('BENCH_MODEL_API_KEY', None)
    if mode not in ('preflight', 'paid') or task not in runner.DEEP_SWE:
        raise SystemExit('invalid selection')
    index, calls, units, history = schedule(os.environ['GITHUB_JOB'], task, os.environ['PRIOR'])
    verify_controls(task, [json.loads(r) for r in (RESULTS / 'trials.jsonl').read_text().splitlines()])
    probe = RESULTS / 'preflight.json'
    if mode == 'preflight':
        if key is not None:
            raise SystemExit('preflight must not receive a key')
        with probe.open('x') as out:
            row = runner.run_trial(task, 0, CLIENT, synthetic, history=history)
            row.pop('peak_cny', None)
            json.dump(row, out)
        if not preflight_ok(task, row):
            print('Preflight failed', row.get('stage'), row['error'], row['stop'], len(row['events']))
            raise SystemExit('transport or independent verifier check failed')
        return
    if not permitted(os.environ, json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())):
        raise SystemExit('not the authorized one-shot push')
    check = json.loads(probe.read_text())
    if check.get('history') != history or not preflight_ok(task, check):
        raise SystemExit('failed preflight')
    if not key or not key.strip() or not key.isascii() or not key.isprintable():
        raise SystemExit('missing or invalid secret format')
    with (RESULTS / 'paid.json').open('x') as out:
        row = runner.run_trial(task, 1, CLIENT, lambda payload: runner.post(key.strip(), payload, CLIENT),
                               history=history, prior_units=units)
        row['prior_units'] = units
        row['prior_calls'] = calls
        row['slot'] = index
        row['valid'] = completed(row, prior_units=units)
        json.dump(row, out)
    print(task, 'reward', row['reward'], 'stop', row['stop'], 'error', row['error'],
          'attempts', len(row['events']), 'peak CNY estimate', row.get('peak_cny'), flush=True)
    # A complete, independently graded, metered arguments rejection is an
    # invalid run. Preserve it as such, without replaying the rejected batch.
    rejected = (row.get('chat_error') == 'arguments' and row['stop'] == 'model'
                and row.get('finish') == 3 and row.get('session_error') == row.get('host_error') == 0
                and row.get('dispatches') == len(row['events']) and 0 < len(row['events']) <= 256
                and row.get('dispatch_limit') == 256 and 0 < row.get('steps', 0) <= 768
                and runner.finished(row) and all(runner.metered(e, CLIENT) for e in row['events'])
                and runner.peak_units(row['events'][:-1]) < min(runner.TRIAL_UNITS, runner.STUDY_UNITS-units))
    if not row['valid'] and not rejected and not local_resource_stop(row, units):
        raise SystemExit('stopped on service, integration, metering or verifier failure')
    calls += len(row['events'])
    units += runner.peak_units(row['events'])
    if calls > 1536 or (index < len(SLOTS)-1 and units >= runner.STUDY_UNITS):
        raise SystemExit('no more spending permitted')
    with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
        print(f'ledger={index+1},{calls},{units}', file=output)


if __name__ == '__main__':
    main()
