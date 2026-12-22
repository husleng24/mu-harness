"""Reconcile a fixed DeepSWE comparison from six redacted GitHub artifacts, offline."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
from zipfile import ZipFile

import deep_swe
import report
import runner

ARMS = ('decision', 'checkpoint')
SLOTS = [(task, history) for history in ARMS for task in runner.DEEP_SWE]
COMMITTED = ('committed', 'both')
FINAL = {'clean': ('clean', 'pending'), 'pending': ('pending',),
         'committed': COMMITTED, 'both': ('both',)}


def read_trial(path):
    with ZipFile(path) as archive:
        if sorted(archive.namelist()) != ['paid.json', 'preflight.json', 'runner.txt', 'trials.jsonl']:
            raise ValueError('unexpected or duplicate artifact entries')
        worker, = re.findall(r'^([a-f0-9]{64})  build/mu-worker$', archive.read('runner.txt').decode(), re.M)
        controls = [json.loads(line) for line in archive.read('trials.jsonl').splitlines()]
        probe = json.loads(archive.read('preflight.json'))
        row = json.loads(archive.read('paid.json'))
    deep_swe.verify_controls(row['task'], controls)
    if probe['history'] != row['history'] or not deep_swe.preflight_ok(row['task'], probe):
        raise ValueError('missing or mismatched synthetic control')
    report.validate_candidate(probe)
    report.activity_metrics(probe)
    return worker, row


def score(row, slot, calls, units):
    task, history = SLOTS[slot]
    checksum, new, old = runner.DEEP_SWE[task]
    events = row['events']
    counts = ('slot', 'sample', 'prior_calls', 'prior_units', 'reward', 'f2p_passed', 'p2p_passed',
              'f2p_total', 'p2p_total')
    if (any(type(row.get(k)) is not int for k in counts)
            or (row['slot'], row['task'], row['history'], row['checksum']) != (slot, task, history, checksum)
            or row['sample'] != 1 or row['client'] != deep_swe.CLIENT or row['error']
            or (row['prior_calls'], row['prior_units']) != (calls, units)
            or not 0 < len(events) <= runner.request_limit(deep_swe.CLIENT)
            or not all(runner.metered(e, deep_swe.CLIENT) for e in events)
            or runner.peak_units(events[:-1]) >= min(runner.TRIAL_UNITS, runner.STUDY_UNITS - units)
            or row['peak_cny'] != runner.peak_cny(events)
            or row['valid'] is not deep_swe.completed(row, prior_units=units)):
        raise ValueError('invalid assignment, accounting or validity')
    if 'rejected_index_bytes' in row and not runner.measured_index_failure(row['stop'], row):
        raise ValueError('unsubstantiated index diagnosis')
    # An assistant turn may add at most one reasoning segment. A rebuild
    # starts with no native messages, even when it retains raw observations.
    turns = 0
    for event in events:
        if not event['observations']:
            turns = 0
        if (type(event.get('reasoning_replays')) is not int or not 0 <= event['reasoning_replays'] <= turns
                or type(event.get('request_bytes')) is not int or not 0 < event['request_bytes'] <= runner.LIMIT):
            raise ValueError('invalid history or request size')
        turns += 1
    if (row['reward'] not in (0, 1) or row['f2p_total'] != new or row['p2p_total'] != old
            or not 0 <= row['f2p_passed'] <= new or not 0 <= row['p2p_passed'] <= old):
        raise ValueError('invalid verifier result')
    states = [event['tracked_before'] for event in events] + [row['tracked_final']]
    if (any(s not in FINAL for s in states) or states[0] in COMMITTED
            or row['delivery'] not in FINAL[states[-1]]):
        raise ValueError('missing or inconsistent Git state')
    # Boundary i follows response i, including the final sample at worker exit.
    # Pre-existing dirty files do not identify the first write by this worker.
    change = next((i for i, s in enumerate(states) if s != 'clean'), None) if states[0] == 'clean' else None
    commit = next((i for i, s in enumerate(states) if s in COMMITTED), None)
    if row['stop'] != 'cost_budget':
        report.validate_candidate(row)
        report.activity_metrics(row)
    elif not row['valid']:
        raise ValueError('cost stop below threshold')
    delivered = (row['valid'] and row['stop'] == 'complete' and row['delivery'] in COMMITTED
                 and row['reward'] == 1 and row['f2p_passed'] == new and row['p2p_passed'] == old)
    totals = {k: sum(e[k] for e in events) for k in ('input', 'hit', 'miss', 'output', 'repeated')}
    return dict(task=task, history=history, valid=row['valid'], stop=report.stop_cause(row), delivered=delivered,
                reward=row['reward'], new=row['f2p_passed'], old=row['p2p_passed'], old_lost=old-row['p2p_passed'],
                initial=states[0], first_change=change, first_commit=commit, delivery=row['delivery'],
                calls=len(events), suggested=sum(len(e['tools']) for e in events), executed=row.get('executed'),
                outcomes=row.get('observations'), native_requests=sum(e['observations'] > 0 for e in events),
                seconds=row['seconds'], peak_cny=row['peak_cny'],
                estimated_cny=round(math.fsum(report.amount(e) for e in events), 8), **totals)


def summarize(trials):
    delivered = sum(r['delivered'] for r in trials)
    price = round(math.fsum(r['peak_cny'] for r in trials), 8)
    estimate = round(math.fsum(r['estimated_cny'] for r in trials), 8)
    totals = {k: report.total(r[k] for r in trials) for k in (
        'valid', 'calls', 'input', 'output', 'hit', 'miss', 'suggested', 'executed', 'outcomes',
        'repeated', 'native_requests', 'old_lost')}
    return dict(trials=len(trials), deliveries=delivered, seconds=round(math.fsum(r['seconds'] for r in trials), 2),
                peak_cny=price, peak_cny_per_delivery=round(price/delivered, 8) if delivered else None,
                estimated_cny=estimate, estimated_cny_per_delivery=round(estimate/delivered, 8) if delivered else None,
                **totals)


def checkpoint_neighbors(traces):
    """Count proposals around the first HTTP attempt of each new Checkpoint segment."""
    totals = {kind: dict(requests=0, proposals=0, repeated=0, from_first_two=0, outside_tail=0)
              for kind in ('before', 'rebuild', 'after')}
    for events in traces:
        first, last = {}, {}
        # Opaque equality classes restart at one for each task. No observations
        # on the initial request means startup, not a history rebuild.
        centers = {i for i, e in enumerate(events) if i and not e['observations']}
        for i, event in enumerate(events):
            counts = dict(requests=1, proposals=len(event['call_groups']), repeated=0, from_first_two=0, outside_tail=0)
            for group in event['call_groups']:
                if group in last:
                    counts['repeated'] += 1
                    counts['from_first_two'] += first[group] < 2
                    # Two recent raw batches are retained. A duplicate in
                    # the current batch must not count as a missing old key.
                    counts['outside_tail'] += i - last[group] > 2
                else:
                    first[group] = i
                last[group] = i
            for label, center in (('before', i+1), ('rebuild', i), ('after', i-1)):
                if center in centers:
                    for key, value in counts.items():
                        totals[label][key] += value
    return totals


def compare(rows):
    if len(rows) != len(SLOTS):
        raise ValueError('expected six distinct funded slots')
    trials = []
    calls = units = 0
    ordered = sorted(rows, key=lambda r: r['slot'])
    for slot, row in enumerate(ordered):
        trials.append(score(row, slot, calls, units))
        calls += len(row['events'])
        units += runner.peak_units(row['events'])
    half = len(runner.DEEP_SWE)
    pairs = [(a, b) for a, b in zip(trials[:half], trials[half:]) if a['valid'] and b['valid']]
    outcomes = Counter(b['delivered'] - a['delivered'] for a, b in pairs)
    transfer = any(b['task'] != SLOTS[0][0] and b['delivered'] and not a['delivered'] for a, b in pairs)
    retest = len(pairs) == half and transfer and not outcomes[-1] and not any(b['old_lost'] for _, b in pairs)
    return dict(calls=calls, peak_cny=units/runner.UNITS_PER_CNY,
                estimated_cny=round(math.fsum(r['estimated_cny'] for r in trials), 8), retest=retest,
                paired=dict(wins=outcomes[1], ties=outcomes[0], losses=outcomes[-1]),
                checkpoint_neighbors=checkpoint_neighbors(row['events'] for row in ordered[half:]),
                arms={arm: summarize([r for r in trials if r['history'] == arm]) for arm in ARMS},
                trials=trials)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('artifacts', nargs=len(SLOTS), type=Path)
    parser.add_argument('--require-gain', action='store_true', help='exit 3 unless independent replication is warranted')
    args = parser.parse_args()
    workers, rows = zip(*(read_trial(path) for path in args.artifacts))
    if len(set(workers)) != 1:
        raise ValueError('workers differ')
    result = compare(rows)
    print(json.dumps(dict(worker=workers[0], **result), indent=2))
    if args.require_gain and not result['retest']:
        raise SystemExit(3)


if __name__ == '__main__':
    main()
