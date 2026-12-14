"""Validate the complete, balanced experiment before reporting any ranking."""
import argparse
import csv
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from runner import (AGENTS, CHAT_ERRORS, CHAT_MAX_ACTIONS, DIAGNOSTICS, FROZEN, STUDIES, TASKS, TOOL_COUNTS,
                    finished, frozen_inventory, host_capacity, mu_stop, request_limit, schedule, terminal_reply_matches)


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
    """Classify raw trials or previously projected CSVs, independently of reward."""
    if not row.get('client', 'mu').startswith('mu'):
        return row['stop']
    session = str(row.get('session_error'))
    if row['stop'] == 'budget':
        finish = str(row.get('finish', row.get('kernel_finish')))
        if (session, finish) == ('3', '-1'):
            return 'requests'
        if (session, finish) == ('0', '4'):
            return 'steps'
        if 'finish' in row:
            raise ValueError('inconsistent budget outcome')
        return 'unknown_budget'
    if row['stop'] == 'host':
        if session in ('1', '4'):
            return 'session_resource' if session == '1' else 'summary_failed'
        return {'2': 'host_capacity', '6': 'cleanup'}.get(str(row.get('host_error')), 'host')
    if row['stop'] == 'model':
        if row.get('chat_error') in CHAT_ERRORS:
            return row['chat_error']
        if 'events' not in row:
            return 'length' if row.get('last_finish') == 'length' else 'model_unknown'
        if row.get('dispatches', 0) > sum(not e.get('summary') for e in row['events']):
            return 'model_unknown'
        last = row['events'][-1]
        if last.get('finish') == 'length':
            return 'length'
        if len(last.get('tools', [])) > CHAT_MAX_ACTIONS:
            return 'oversized_batch'
        return 'model_unknown'
    return row['stop']


def capacity_stop(row):
    reason = row.get('stop_cause') or stop_cause(row)
    return reason in ('capacity', 'host_capacity', 'output_capacity', 'wire_capacity', 'action_limit', 'history')


def trial(row):
    events = row['events']
    if (not finished(row) or row['checksum'] != TASKS[row['task']] or row['reward'] not in (0, 1)
            or len(events) > request_limit(row['client'])
            or any(e.get('status') != 200 for e in events)):
        raise ValueError('incomplete or invalid trial; inspect the raw artifacts')
    cost = total(amount(e) for e in events)
    tools = Counter(name for e in events for name in e.get('tools', []))
    return dict(task=row['task'], sample=row['sample'], client=row['client'], reward=int(row['reward']),
                stop=row['stop'], requests=len(events), dispatches=row.get('dispatches'),
                last_finish=events[-1].get('finish'), last_output=events[-1].get('output'),
                last_calls=len(events[-1]['tools']) if 'tools' in events[-1] else None,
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
    audit = _inventory(study, original)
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


def validate_worker(row):
    """Only new workers have a full set of independently measured stages."""
    fields = (*TOOL_COUNTS, *DIAGNOSTICS, 'observations', 'tool_errors', 'denied', 'dispatches', 'dispatch_limit')
    if any(type(row.get(k)) is not int or row[k] < 0 for k in fields):
        raise ValueError('missing or invalid worker diagnostics')
    code = row.get('chat_error')
    if (not isinstance(code, str) or (code not in CHAT_ERRORS and code != 'none')
            or row.get('dispatch_limit') != request_limit(row.get('client'))):
        raise ValueError('missing or invalid worker configuration or Chat diagnosis')
    if (not row['executed'] <= row['authorized'] <= row['validated'] <= row['proposed']
            or row['invalid'] > row['tool_errors'] or row['tool_errors'] + row['denied'] > row['observations']
            or row['denied'] > row['validated'] - row['authorized'] or row['observations'] > row['proposed']
            or not row['dispatches'] + row['observations'] <= row['steps'] <= 64
            or row['cleanup_failed'] > 1 or row['observation_missing'] > 1):
        raise ValueError('contradictory worker stages')
    published = row['observations'] - row['denied'] - row['invalid']
    if (not published <= row['executed'] <= published + 1 or
            any(row[k] > published for k in ('truncated', 'nonzero', 'launch', 'timeouts',
                                             'incomplete', 'signals', 'not_started', 'tool_cleanup'))):
        raise ValueError('contradictory worker execution counts')


def validate_keep(row):
    # The historical worker reports overlapping counters, all sampled after
    # publication. Rejected protocol batches need not have observations.
    counts = ('observations', 'tool_errors', 'denied', *TOOL_COUNTS)
    if any(type(row.get(k)) is not int or not 0 <= row[k] <= row['observations'] for k in counts):
        raise ValueError('missing or inconsistent Keep counts')
    if row['invalid'] > row['tool_errors'] or row['denied']:
        raise ValueError('unexpected denial or contradictory observation statuses')
    # These workers use Keep with a fixed main dispatch limit, no auxiliary
    # model or retries. Serialization can fail before the final HTTP call.
    limit = request_limit(row['client'])
    bounds = {'finish': (-1, 6), 'host_error': (0, 10), 'session_error': (0, 5),
              'dispatches': (len(row['events']), min(limit, len(row['events']) + 1))}
    if (any(type(row.get(k)) is not int or not lo <= row[k] <= hi for k, (lo, hi) in bounds.items())
            or row['stop'] != mu_stop(row)
            or (row['finish'] < 0 and not (row['host_error'] or row['session_error']))
            or (row['session_error'] == 3 and (row['finish'] != -1 or row['dispatches'] != limit))):
        raise ValueError('missing or contradictory Keep outcome')


def validate_candidate(row):
    """The two new studies require actual stage and HTTP measurements."""
    validate_worker(row)
    validate_keep(row)
    events = row['events']
    if (not finished(row) or row['summary_dispatches'] or row['last_request_id'] == 0
            or type(row.get('seconds')) not in (int, float) or not math.isfinite(row['seconds']) or row['seconds'] < 0
            or type(row.get('agent_ms')) is not int or row['agent_ms'] < 0):
        raise ValueError('unexpected worker, missing latency, unrankable stop or cleanup failure')
    # At a Host reservation failure, only a partially observed batch can
    # leave a tool request outstanding. A model reservation already consumed
    # a dispatch. Neither case can reach the corresponding external call.
    blocked = host_capacity(row)
    pending_tool = blocked and row['observations'] < row['proposed']
    exhausted = row['session_error'] == 3
    if ((exhausted and row['host_error'] != 7)
            or row['steps'] != row['dispatches'] + row['observations'] + int(exhausted or pending_tool)
            or not row['validated'] == row['authorized'] == row['executed'] == row['observations'] - row['invalid']):
        raise ValueError('inconsistent Keep steps or unpublished execution')
    code = row.get('chat_error')
    before_send = (blocked and not pending_tool) or (row['stop'] == 'model' and code in ('input', 'request'))
    if ((code != 'none') != (row['stop'] == 'model')
            or row['dispatches'] != len(events) + int(before_send)
            or row['finish'] == 4 and row['steps'] != 64):
        raise ValueError('inconsistent stop reason or missing HTTP attempt')
    terminal_reply = row['finish'] in (0, 1, 3) and not before_send
    proposals = accepted_calls(row, terminal_reply)
    if row['proposed'] != proposals or (not pending_tool and row['finish'] != 4
                                        and proposals != row['observations']):
        raise ValueError('inconsistent accepted or observed calls')


def accepted_calls(row, terminal_reply):
    """Count Keep batches from the HTTP trace, independently of the worker."""
    events = row['events']
    proposals = 0
    for i, event in enumerate(events):
        calls = event.get('tools')
        if (event.get('model') != 'deepseek-flash' or not isinstance(calls, list)
                or any(not isinstance(name, str) for name in calls)
                or any(type(event.get(k)) is not int or event[k] < 0
                       for k in ('repeated', 'observations', 'elapsed_ms', 'request_bytes'))
                or event['repeated'] > len(calls) or event['observations'] != proposals
                or event['observations'] > row['observations']
                or not event['request_bytes']):
            raise ValueError('missing or inconsistent HTTP diagnostics or unexpected pricing model')
        # Every subsequent request echoes the entire preceding batch. A
        # terminal response can contain calls rejected as a unit by Chat.
        if terminal_reply and i == len(events) - 1:
            if not terminal_reply_matches(row['finish'], event):
                raise ValueError('inconsistent terminal Chat reply')
            if ((row['chat_error'] == 'action_limit' and len(calls) <= CHAT_MAX_ACTIONS) or
                    (row['chat_error'] == 'length' and event.get('finish') != 'length')):
                raise ValueError('inconsistent Chat failure evidence')
            break
        if event.get('finish') != 'tool_calls' or not 1 <= len(calls) <= CHAT_MAX_ACTIONS:
            raise ValueError('missing or oversized accepted batch')
        proposals += len(calls)
    return proposals


def load(paths, study=None):
    arms = STUDIES[study] if study else AGENTS
    expected = {(task, sample, client) for task in TASKS for stage in ((study,) if study else ('pilot', 'cohort'))
                for sample, client in schedule(task, stage)}
    rows, formats = [], set()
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
        # Historical memory trials already have summary_dispatches, but
        # only the observer-based worker supplies the other stage counts.
        measured = any(k in row for k in ('dispatch_limit', 'chat_error', *DIAGNOSTICS)
                       if k != 'summary_dispatches' or study != 'memory')
        if row['client'].startswith('mu'):
            formats.add(measured)
        if study == 'position' or (study == 'budget' and measured):
            validate_candidate(row)
        elif measured:
            validate_worker(row)
        if study == 'capture':
            validate_keep(row)
        record = trial(row)
        if record['cny'] is None or any(e.get('model') != 'deepseek-flash' for e in row['events']):
            raise ValueError('unexpected provider model or usage')
        if study or measured:
            for field in TOOL_COUNTS:
                record[field] = row.get(field)
        if study == 'memory':
            record.update(memory_metrics(row))
        if measured:
            record.update({k: row[k] for k in DIAGNOSTICS})
            record['dispatch_limit'] = row['dispatch_limit']
            record['chat_error'] = row['chat_error']
        # Only the raw event can distinguish an oversized final proposal
        # from an otherwise unknown failure. Classify before dropping it.
        record['stop_cause'] = stop_cause(row)
        if measured or study in ('budget', 'memory'):
            reserved = row['dispatches'] + row.get('summary_dispatches', 0)
            if record['stop_cause'] == 'requests' and reserved != request_limit(row['client']):
                raise ValueError('incorrect session request budget')
        if study in FROZEN:
            record['prior_state'] = row.get('resumed_from', 'finished')
        rows.append(record)
    if len(formats) > 1:
        raise ValueError('inconsistent worker diagnostics')
    if expected:
        raise ValueError(f'{len(expected)} missing trials')
    return sorted(rows, key=lambda r: (list(TASKS).index(r['task']), r['sample'], arms.index(r['client'])))


def inventory(study, records):
    """Audit per-task prefixes without converting partial work into a score."""
    if study in FROZEN:
        records = list(records)
        if any('resumed_from' in row for row in records):
            records = reconcile(study, records)
    return _inventory(study, records)


def _inventory(study, records):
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
            stopped = row['stop'] in ('http_402', 'http_429', 'transport', 'timeout')
            if stopped:
                last = events[-1]
                reasons = (f"http_{last['status']}",) if 'status' in last else ('transport', 'timeout')
                if row['stop'] not in reasons or any(k in last for k in ('input', 'hit', 'miss', 'output')):
                    raise ValueError('stop reason does not match last attempt')
            else:
                trial(row)
            priced = events[:-1] if stopped else events
            if any(e.get('status') != 200 or e.get('model') != 'deepseek-flash' for e in priced):
                raise ValueError('unexpected response before trial ended')
            costs = [cost for e in priced if (cost := amount(e)) is not None]
            entry.update(state='interrupted' if stopped else 'finished', observed_reward=int(row['reward']),
                         stop=row['stop'], http_attempts=len(events), priced_responses=len(costs),
                         known_cny=round(sum(costs), 8) if costs else None,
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
        fields = dict.fromkeys(key for row in rows for key in row)
        # Keep the console's evidence even for frozen CSVs predating these columns.
        if 'steps' not in fields:
            fields.pop('last_calls', None)
            if args.study not in ('budget', 'memory'):
                fields.pop('stop_cause', None)
        writer = csv.DictWriter(file, fieldnames=fields, lineterminator='\n', extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)
    if args.inventory:
        print('Inventory only:', Counter(r['state'] for r in rows))
        return
    if args.study in FROZEN:
        for label, resumed in (('initial finished', False), ('resumed', True)):
            batch = [r for r in rows if (r['prior_state'] != 'finished') == resumed]
            print(label, len(batch), 'requests', sum(r['requests'] for r in batch),
                  'CNY', round(sum(r['cny'] for r in batch), 8))
        cuts = [r for r in frozen_inventory(args.study) if r['state'] == 'interrupted']
        print('initial interrupted (excluded)', len(cuts),
              'unpriced attempts', sum(int(r['http_attempts']) - int(r['priced_responses']) for r in cuts),
              'known CNY', round(sum(float(r['known_cny']) for r in cuts if r['known_cny']), 8))
    for task in TASKS:
        for client in arms:
            group = [r for r in rows if r['task'] == task and r['client'] == client]
            print(task, client, ''.join(str(r['reward']) for r in group),
                  'CNY', round(sum(r['cny'] for r in group), 8),
                  'truncated', total(r.get('truncated') for r in group),
                  'capacity stops', sum(map(capacity_stop, group)),
                  f'final replies with >{CHAT_MAX_ACTIONS} calls',
                  sum(r['last_calls'] is not None and r['last_calls'] > CHAT_MAX_ACTIONS for r in group))
    for client in arms:
        group = [r for r in rows if r['client'] == client]
        sums = {k: total(r[k] for r in group) for k in ('reward', 'requests', 'calls', 'process_calls', 'repeated_calls',
                'input', 'hit', 'output', 'cny', 'observations', 'tool_errors', 'denied')}
        if sums['cny'] is not None and sums['reward']:
            sums['cny_per_pass'] = sums['cny'] / sums['reward']
        if 'truncated' in group[0]:
            sums.update({k: total(r[k] for r in group) for k in TOOL_COUNTS})
        if 'steps' in group[0]:
            sums.update({k: total(r[k] for r in group) for k in DIAGNOSTICS if k != 'last_request_id'})
        false_finish = sum(r['stop'] == 'complete' and not r['reward'] for r in group)
        seconds = sorted(r['seconds'] for r in group)
        print(client, sums, Counter(r['stop_cause'] for r in group), 'complete_but_failed', false_finish,
              'median_seconds', median(seconds), 'p95_seconds', seconds[(95 * len(seconds) - 1) // 100])


if __name__ == '__main__':
    main()
