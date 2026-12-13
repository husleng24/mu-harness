"""Validate the complete, balanced experiment before reporting any ranking."""
import argparse
import csv
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from runner import AGENTS, FROZEN, STUDIES, TASKS, frozen_inventory, request_limit, schedule


def amount(event):
    # Frozen Flash CNY list prices per million tokens (2026-12-12).
    # Public holidays require manual review outside this weekend's experiment.
    dt = datetime.fromtimestamp(event['utc'], tz=timezone.utc)
    if dt.weekday() < 5 and (1 <= dt.hour < 4 or 6 <= dt.hour < 10):
        raise ValueError('check rate period and holidays before pricing a weekday peak request')
    if any(type(event.get(k)) is not int or event[k] < 0 for k in ('input', 'output', 'hit', 'miss')):
        return None
    if event['input'] != event['hit'] + event['miss']:
        raise ValueError('cache counters disagree with total input')
    return (event['hit'] * 2 + event['miss'] * 100 + event['output'] * 400) / 100000000


def total(values):
    items = list(values)
    return None if None in items else sum(items)


def stop_cause(row):
    """Classify mu stops from recorded evidence, independently of reward."""
    if row['stop'] == 'budget':
        if row['session_error'] == 3 and row['finish'] == -1:
            return 'requests'
        if row['session_error'] == 0 and row['finish'] == 4:
            return 'steps'
        raise ValueError('inconsistent budget outcome')
    if row['stop'] == 'host':
        return {1: 'session_resource', 4: 'summary_failed'}.get(row['session_error'], 'host')
    if row['stop'] == 'model':
        if row.get('dispatches', 0) > sum(not e.get('summary') for e in row['events']):
            return 'model_unknown'
        last = row['events'][-1]
        if last.get('finish') == 'length':
            return 'length'
        if len(last.get('tools', [])) > 8:
            return 'oversized_batch'
        return 'model_unknown'
    return row['stop']


def trial(row):
    events = row['events']
    if (row['checksum'] != TASKS[row['task']] or row['error'] or row['reward'] not in (0, 1)
            or not 1 <= len(events) <= request_limit(row['client']) or not row['stop']
            or any(e.get('status') != 200 for e in events)):
        raise ValueError('incomplete or invalid trial; inspect the raw artifacts')
    cost = total(amount(e) for e in events)
    tools = Counter(name for e in events for name in e.get('tools', []))
    return dict(task=row['task'], sample=row['sample'], client=row['client'], reward=int(row['reward']),
                stop=row['stop'], requests=len(events), dispatches=row.get('dispatches'),
                last_finish=events[-1].get('finish'), last_output=events[-1].get('output'),
                peak_request_bytes=max(e.get('request_bytes', 0) for e in events) or None,
                calls=sum(tools.values()), process_calls=tools['bash'] + tools['run_process'],
                observations=row.get('observations'),
                echoed_observations=events[-1].get('observations'),
                repeated_calls=sum(e.get('repeated', 0) for e in events), tool_errors=row.get('tool_errors'),
                denied=row.get('denied'), host_error=row.get('host_error'), session_error=row.get('session_error'),
                kernel_finish=row.get('finish'), input=total(e.get('input') for e in events),
                hit=total(e.get('hit') for e in events), output=total(e.get('output') for e in events),
                cny=None if cost is None else round(cost, 8), agent_ms=row.get('agent_ms'), seconds=row['seconds'])


def memory_metrics(row):
    """Separate actual auxiliary HTTP costs from dispatch reservations."""
    events = row['events']
    if any(type(e.get('summary')) is not bool for e in events):
        raise ValueError('missing memory request role')
    aux = [e for e in events if e['summary']]
    main, summaries = row['dispatches'], row['summary_dispatches']
    if (not 1 <= len(events) - len(aux) <= main or len(aux) > summaries
            or main + summaries > request_limit(row['client']) or row['archived_records']
            or not 0 <= row['generations'] <= main
            or (row['client'] == 'mu-keep' and (summaries or row['generations']))):
        raise ValueError('invalid memory dispatches, generation or incomplete public history')
    cost = total(amount(e) for e in aux)
    if cost is None:
        raise ValueError('missing auxiliary usage')
    return dict(generations=row['generations'], summary_dispatches=summaries, summary_requests=len(aux),
                summary_finish=row['summary_finish'], summary_error=row['summary_error'],
                summary_input=sum(e['input'] for e in aux), summary_output=sum(e['output'] for e in aux),
                summary_cny=round(cost, 8))


def reconcile(study, records):
    """Validate both batches, never choose between outcomes by their reward."""
    original = [r for r in records if 'resumed_from' not in r]
    audit = inventory(study, original)
    if [{k: '' if v is None else str(v) for k, v in r.items()} for r in audit] != frozen_inventory(study):
        raise ValueError('initial batch does not reproduce the frozen inventory')
    states = {(r['task'], r['sample'], r['client']): r['state'] for r in audit}
    for row in records:
        state = states.get((row['task'], row['sample'], row['client']))
        if state is None:
            raise ValueError('unexpected recovery slot')
        if 'resumed_from' in row:
            if state == 'finished' or row['resumed_from'] != state:
                raise ValueError('unplanned replacement')
        elif state == 'interrupted':
            continue
        yield row


def load(paths, study=None):
    arms = STUDIES[study] if study else AGENTS
    expected = {(task, sample, client) for task in TASKS for stage in ((study,) if study else ('pilot', 'cohort'))
                for sample, client in schedule(task, stage)}
    rows = []
    records = (json.loads(line) for path in paths for line in path.read_text().splitlines())
    if study in FROZEN:
        records = reconcile(study, list(records))
    for row in records:
        if row.get('study') != study:
            raise ValueError('mismatched study')
        key = (row['task'], row['sample'], row['client'])
        if key not in expected:
            raise ValueError(f'unexpected or repeated observation: {key}')
        expected.remove(key)
        record = trial(row)
        if record['cny'] is None or any(e.get('model') != 'deepseek-flash' for e in row['events']):
            raise ValueError('unexpected provider model or usage')
        if study:
            for field in ('invalid', 'truncated', 'nonzero', 'launch', 'timeouts'):
                record[field] = row.get(field)
        if study == 'memory':
            record.update(memory_metrics(row))
        if study in ('budget', 'memory'):
            record['stop_cause'] = stop_cause(row)
            reserved = row['dispatches'] + row.get('summary_dispatches', 0)
            if record['stop_cause'] == 'requests' and reserved != request_limit(row['client']):
                raise ValueError('incorrect session request budget')
        if study in FROZEN:
            record['prior_state'] = row.get('resumed_from', 'finished')
        rows.append(record)
    if expected:
        raise ValueError(f'{len(expected)} missing trials')
    return sorted(rows, key=lambda r: (list(TASKS).index(r['task']), r['sample'], arms.index(r['client'])))


def inventory(study, records):
    """Audit per-task prefixes without converting partial work into a score."""
    pending = {}
    for row in records:
        key = (row['task'], row['sample'], row['client'])
        if row.get('study') != study or key in pending:
            raise ValueError('wrong study or duplicate attempt')
        pending[key] = row
    slots = []
    for task, checksum in TASKS.items():
        stopped = False
        for sample, client in schedule(task, study):
            row = pending.pop((task, sample, client), None)
            entry = dict(task=task, sample=sample, client=client, state='not_started', observed_reward=None,
                         stop=None, http_attempts=None, priced_responses=None, known_cny=None,
                         observations=None, tool_errors=None, truncated=None, kernel_finish=None)
            slots.append(entry)
            if row is None:
                stopped = True
                continue
            if stopped or row['checksum'] != checksum or row['error'] or row['reward'] not in (0, 1):
                raise ValueError('unexpected trial after stop, bad checksum or infrastructure failure')
            events = row['events']
            if not 1 <= len(events) <= request_limit(client):
                raise ValueError('invalid attempt count')
            stopped = row['stop'] in ('http_402', 'http_429', 'transport')
            if stopped:
                last = events[-1]
                reason = f"http_{last['status']}" if 'status' in last else 'transport'
                if row['stop'] != reason or any(k in last for k in ('input', 'hit', 'miss', 'output')):
                    raise ValueError('stop reason does not match last attempt')
            else:
                trial(row)
            priced = events[:-1] if stopped else events
            if any(e.get('status') != 200 or e.get('model') != 'deepseek-flash' for e in priced):
                raise ValueError('unexpected response before trial ended')
            known = total(amount(e) for e in priced)
            entry.update(state='interrupted' if stopped else 'finished', observed_reward=int(row['reward']),
                         stop=row['stop'], http_attempts=len(events), priced_responses=len(priced),
                         known_cny=round(known, 8) if priced and known is not None else None,
                         observations=row.get('observations'), tool_errors=row.get('tool_errors'),
                         truncated=row.get('truncated'), kernel_finish=row.get('finish'))
    if pending:
        raise ValueError('unexpected task, sample or arm')
    return slots


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study', choices=STUDIES)
    parser.add_argument('--inventory', action='store_true', help='Audit interrupted studies, without ranking')
    parser.add_argument('paths', type=Path, nargs='+')
    args = parser.parse_args()
    arms = STUDIES[args.study] if args.study else AGENTS
    if args.inventory:
        if not args.study:
            parser.error('--inventory requires --study')
        rows = inventory(args.study, (json.loads(s) for p in args.paths for s in p.read_text().splitlines()))
    else:
        rows = load(args.paths, args.study)
    name = (args.study or 'trials') + ('-inventory' if args.inventory else '')
    with open(name + '.csv', 'x', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=rows[0], lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    if args.inventory:
        print('Inventory only:', Counter(r['state'] for r in rows))
        return
    for task in TASKS:
        print(task, *[''.join(str(r['reward']) for r in rows if r['task'] == task and r['client'] == client)
                      for client in arms])
    for client in arms:
        group = [r for r in rows if r['client'] == client]
        sums = {k: total(r[k] for r in group) for k in ('reward', 'requests', 'calls', 'process_calls', 'repeated_calls',
                'input', 'hit', 'output', 'cny', 'observations', 'tool_errors', 'denied')}
        if sums['cny'] is not None and sums['reward']:
            sums['cny_per_pass'] = sums['cny'] / sums['reward']
        false_finish = sum(r['stop'] == 'complete' and not r['reward'] for r in group)
        print(client, sums, Counter(r['stop'] for r in group), 'complete_but_failed', false_finish,
              'median_seconds', median(r['seconds'] for r in group))


if __name__ == '__main__':
    main()
