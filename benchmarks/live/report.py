"""Validate the complete, balanced experiment before reporting any ranking."""
import argparse
import csv
import json
import math
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from statistics import median

from runner import (AGENTS, CHAT_ERRORS, CHAT_MAX_ACTIONS, DIAGNOSTICS, FROZEN, LONG, MEASURED_STUDIES, OUTCOMES, READ_ERRORS,
                    READ_SHAPES, REFERENCE_ARMS, WRITE_CLIENTS, WRITE_SHAPES,
                    PRE_FORK_ERRORS, STUDIES, TOOL_RESULTS, tasks_for,
                    TOOL_COUNTS, billable_usage, finished, frozen_inventory, host_capacity, metered, mu_stop, output_limit, request_limit,
                    reference_length, resource_details, schedule, step_limit, terminal_reply_matches, worker_tools)


def amount(event):
    # Only price peak windows on verified China workdays at the published Flash rates.
    dt = datetime.fromtimestamp(event['utc'], tz=timezone.utc)
    peak = dt.weekday() < 5 and (1 <= dt.hour < 4 or 6 <= dt.hour < 10)
    if peak and dt.date() not in (date(2026, 12, 14), date(2026, 12, 15)):
        raise ValueError('check rate period and holidays before pricing a weekday peak request')
    if any(type(event.get(k)) is not int or event[k] < 0 for k in ('input', 'output', 'hit', 'miss')):
        return None
    if event['input'] != event['hit'] + event['miss']:
        raise ValueError('cache counters disagree with total input')
    units = event['hit'] * 2 + event['miss'] * 100 + event['output'] * 400
    return units * (2 if peak else 1) / 100000000


def total(values):
    items = list(values)
    return None if None in items else sum(items)


def stop_cause(row):
    """Classify raw trials or previously projected CSVs, independently of reward."""
    if not row.get('client', 'mu').startswith('mu'):
        return 'length' if reference_length(row) else row['stop']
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
    return reason in ('capacity', 'host_capacity', 'request_capacity', 'output_capacity', 'wire_capacity',
                      'action_limit', 'history')


def reference(row):
    return row['client'] in REFERENCE_ARMS.get(row.get('study'), ())


def validate_reference(row):
    """Historical mu and external CLIs emit no current Host counters or per-action outcomes."""
    if any(field in row for field in (*DIAGNOSTICS, 'dispatch_limit', 'outcomes', 'chat_error')):
        raise ValueError('unexpected diagnostics on reference')
    n = len(row['events'])
    if (type(row.get('dispatches')) is not int or type(row.get('observations')) is not int
            or row['observations'] < 0 or not n <= row['dispatches'] <= request_limit(row['client'])):
        raise ValueError('inconsistent reference counts')
    if row['client'] != 'mu-original':
        last = row['events'][-1]
        stop = row['stop']
        if (row['dispatches'] != n or (stop not in ('complete', 'budget') and not reference_length(row))
                or row['observations'] != last.get('observations')
                or (stop == 'budget' and n != request_limit(row['client']))
                or (stop == 'complete' and (last.get('finish') != 'stop' or last.get('tools')))):
            raise ValueError('inconsistent reference stop')
    elif (not all(type(row.get(k)) is int for k in ('session_error', 'host_error', 'finish'))
          or row['stop'] != mu_stop(row) or row['dispatches'] - n > int(row['stop'] in ('host', 'model'))):
        raise ValueError('inconsistent original worker stop')


def trial(row):
    events = row['events']
    expected = tasks_for(row.get('study')).get(row['task'])
    if (not finished(row) or not expected or expected != row['checksum']
            or row['reward'] not in (0, 1) or len(events) > request_limit(row['client'])
            or any(e.get('status') != 200 for e in events)):
        raise ValueError('incomplete or invalid trial; inspect the raw artifacts')
    # A completed slot in an interruption inventory must meet the same
    # evidence requirements as a scored slot. Never reschedule by relabeling.
    is_reference = reference(row)
    measured = row.get('study') in MEASURED_STUDIES and not is_reference
    if is_reference:
        validate_reference(row)
    elif measured:
        validate_candidate(row)
    cost = total(amount(e) for e in events)
    tools = Counter(name for e in events for name in e.get('tools', []))
    record = dict(task=row['task'], sample=row['sample'], client=row['client'], reward=int(row['reward']),
                stop=row['stop'], requests=len(events), dispatches=row.get('dispatches'),
                last_finish=events[-1].get('finish'), last_output=events[-1].get('output'),
                last_calls=len(events[-1]['tools']) if 'tools' in events[-1] else None,
                peak_request_bytes=max(e.get('request_bytes', 0) for e in events) or None,
                calls=sum(tools.values()), process_calls=tools['bash'] + tools['run_process'] + tools['exec_command'],
                observations=row.get('observations'),
                echoed_observations=events[-1].get('observations'),
                repeated_calls=sum(e.get('repeated', 0) for e in events), tool_errors=row.get('tool_errors'),
                denied=row.get('denied'), host_error=row.get('host_error'), session_error=row.get('session_error'),
                kernel_finish=row.get('finish'), input=total(e.get('input') for e in events),
                hit=total(e.get('hit') for e in events), output=total(e.get('output') for e in events),
                cny=None if cost is None else round(cost, 8), agent_ms=row.get('agent_ms'), seconds=row['seconds'])
    if measured:
        record.update(activity_metrics(row))
        record.update(max_tokens=output_limit(row['client']),
                      early_length=int(row['chat_error'] == 'length' and len(events) <= 3))
    if row.get('study') == 'reminder':
        if any(e.get('reminder') is not (row['client'] == 'mu-reminder' and i == 19)
               for i, e in enumerate(events, 1)):
            raise ValueError('missing or misplaced budget reminder')
        record.update(reminders=sum(e['reminder'] for e in events),
                      unreturned_observations=row['observations'] - record['echoed_observations'])
    return record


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
    resource_details(row)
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
            or not row['dispatches'] + row['observations'] <= row['steps'] <= step_limit(row.get('client'))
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
    """Scored cohorts still require a completed, admissible worker outcome."""
    if not finished(row):
        raise ValueError('unrankable stop or cleanup failure')
    validate_trace(row)


def validate_trace(row):
    """Reconcile a published main worker trace independently of score eligibility."""
    validate_worker(row)
    validate_keep(row)
    events = row['events']
    if (row['summary_dispatches']
            or type(row.get('seconds')) not in (int, float) or not math.isfinite(row['seconds']) or row['seconds'] < 0
            or type(row.get('agent_ms')) is not int or row['agent_ms'] < 0):
        raise ValueError('unexpected worker or missing latency')
    # Only session allocation can fail before the first Host request.
    # There is no aborted model step or accepted prefix to account for.
    if row.get('resource', {}).get('stage') == 'session_storage':
        if (row['finish'] != -1 or row['host_error'] or row['chat_error'] != 'none'
                or events or row.get('outcomes') != [] or row['dispatches'] or row['observations']
                or any(row[name] for name in DIAGNOSTICS if name != 'cleanup_failed')):
            raise ValueError('unexpected activity before Host startup')
        return
    if not row['last_request_id']:
        raise ValueError('missing worker request ID')
    # At a Host reservation failure, only a partially observed batch can
    # leave a tool request outstanding. A model reservation already consumed
    # a dispatch. Neither case can reach the corresponding external call.
    blocked = host_capacity(row)
    pending_tool = blocked and row['observations'] < row['proposed']
    # Both a rejected dispatch reservation and a failed history rebuild
    # consume the next model step, without a new dispatch or HTTP attempt.
    aborted = row['session_error'] in (1, 3)
    if ((aborted and (row['host_error'] != 7 or row['finish'] != -1))
            or row['steps'] != row['dispatches'] + row['observations'] + int(aborted or pending_tool)
            or not row['validated'] == row['authorized'] == row['executed'] == row['observations'] - row['invalid']):
        raise ValueError('inconsistent Keep steps or unpublished execution')
    code = row.get('chat_error')
    before_send = (blocked and not pending_tool) or (row['stop'] == 'model' and
                                                   code in ('input', 'request', 'request_capacity'))
    if ((code != 'none') != (row['stop'] == 'model')
            or row['dispatches'] != len(events) + int(before_send)
            or row['finish'] == 4 and row['steps'] != step_limit(row['client'])):
        raise ValueError('inconsistent stop reason or missing HTTP attempt')
    terminal_reply = row['finish'] in (0, 1, 3) and not before_send
    proposals = accepted_calls(row, terminal_reply)
    if row['proposed'] != proposals or (not pending_tool and row['finish'] != 4
                                        and proposals != row['observations']):
        raise ValueError('inconsistent accepted or observed calls')


def accepted_calls(row, terminal_reply):
    """Count accepted batches, distinguishing history rebuilds from lost observations."""
    events = row['events']
    proposals = native = 0
    for i, event in enumerate(events):
        if row['client'] in LONG:
            # After rebuilding, the retained groups are in a user message.
            # Only later batches appear as native tool messages.
            rebuild = i >= 3 if row['client'] == 'mu-long' else i >= 9 and (i - 9) % 7 == 0
            if event.get('projected') is not rebuild:
                raise ValueError('unexpected history boundary')
            if rebuild:
                native = 0
        calls = event.get('tools')
        if (event.get('model') != 'deepseek-flash' or not isinstance(calls, list)
                or any(not isinstance(name, str) for name in calls)
                or any(type(event.get(k)) is not int or event[k] < 0
                       for k in ('repeated', 'observations', 'elapsed_ms', 'request_bytes'))
                or event['repeated'] > len(calls) or event['observations'] != native
                or event['observations'] > row['observations']
                or not event['request_bytes']):
            raise ValueError('missing or inconsistent HTTP diagnostics or unexpected pricing model')
        # A terminal response can contain calls rejected as a unit by Chat.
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
        native += len(calls)
    return proposals


def validate_process_counts(row, executed):
    """Reconcile overlapping counters with the published process outcomes."""
    results = Counter(r for _, name, r in executed if name == 'run_process')
    # Older workers published only aggregate counts. Allow every assignment
    # of opaque errors consistent with the observed stages of the launcher.
    opaque = results['error']
    before_fork = row['not_started'] - sum(results[tag] for tag in PRE_FORK_ERRORS)
    forked_errors = opaque - before_fork
    if not 0 <= before_fork <= opaque or row['timeouts'] > opaque:
        raise ValueError('inconsistent pre-fork outcomes')

    # A failed fork cannot also time out. Any remaining launch errors came
    # from a child before exec, which can time out but emits no command output.
    possible_fork_failures = min(before_fork, opaque - row['timeouts'])
    child_launch_errors = max(0, row['launch'] - possible_fork_failures)
    # A nonzero exit can accompany another failure (e.g. a timeout). The
    # worker counts it only in the absence of launch errno, never on signal.
    extra_exits = row['nonzero'] - results['exit_nonzero']
    if (extra_exits < 0 or extra_exits + max(row['signals'], child_launch_errors) > forked_errors
            or row['incomplete'] > forked_errors
            or row['truncated'] + child_launch_errors > sum(results.values()) - row['not_started']):
        raise ValueError('inconsistent process outcomes')


def write_metrics(writes):
    """Count observed proposals. Later turns can see an error, peers in the batch cannot."""
    if any(shape == 'absolute_path' and result != 'invalid' for _, shape, result in writes):
        raise ValueError('absolute write passed validation')
    invalid = Counter(shape for _, shape, result in writes if result == 'invalid')
    rejected = [t for t, shape, r in writes if shape == 'absolute_path' and r == 'invalid']
    replaced = [t for t, _, r in writes if r == 'replaced']
    last = replaced[-1] if replaced else 0
    metrics = {'invalid_write_' + k: invalid[k] for k in WRITE_SHAPES}
    metrics.update(write_observations=len(writes), write_replacements=len(replaced),
                   first_write_absolute=int(bool(writes) and writes[0][1] == 'absolute_path'),
                   write_after_absolute=sum(t < last for t in rejected),
                   write_next_turn=sum(t + 1 in replaced for t in rejected))
    return metrics


def read_metrics(reads):
    """Count rejected calls individually, but recovery opportunities once per response."""
    if any(shape != 'other' and status != 'invalid' for _, shape, status in reads):
        raise ValueError('malformed read passed validation')
    invalid = Counter(shape for _, shape, status in reads if status == 'invalid')
    rejected = {turn for turn, _, status in reads if status == 'invalid'}
    success = {turn for turn, _, status in reads if status == 'ok'}
    last = max(success, default=0)
    return dict({'invalid_read_' + k: invalid[k] for k in READ_SHAPES},
                read_observations=len(reads), first_read_invalid=int(bool(reads) and reads[0][2] == 'invalid'),
                read_invalid_turns=len(rejected), read_later_ok=sum(t < last for t in rejected),
                read_next_ok=sum(t + 1 in success for t in rejected))


def proposal_shapes(event, tool, allowed):
    shapes = event.get(tool + '_shapes', [])
    if (not isinstance(shapes, list) or len(shapes) != event['tools'].count(tool + '_file')
            or any(shape not in allowed for shape in shapes)):
        raise ValueError('missing or inconsistent ' + tool + ' diagnostics')
    return iter(shapes)


def reread_metrics(events, actions):
    """Count exact successful read proposals seen again in a later batch."""
    previous = {}
    first = 1
    possible_writes = reads = repeated = visible = uninterrupted = 0
    for turn, name, group, result in actions:
        # Both long profiles retain two full groups at a rebuild and
        # accumulate native observations until the next rebuild.
        if events[turn - 1]['projected']:
            first = turn - 2
        if name in ('run_process', 'write_file', 'edit_file') and result not in ('invalid', 'denied'):
            possible_writes += 1
        if name != 'read_file' or result != 'ok':
            continue
        reads += 1
        if group in previous:
            last, before = previous[group]
            if last < turn:
                repeated += 1
                visible += last >= first
                uninterrupted += before == possible_writes
        previous[group] = turn, possible_writes
    return dict(read_ok=reads, rereads=repeated, rereads_in_window=visible,
                rereads_without_write_or_process=uninterrupted)


def activity_metrics(row):
    """Pair the published prefix with the worker-independent proposal order."""
    results = row.get('outcomes')
    if (not isinstance(results, list) or len(results) != row['observations']
            or any(not isinstance(t, str) or t not in OUTCOMES for t in results)
            or results.count('invalid') != row['invalid'] or results.count('denied') != row['denied']
            or sum(t not in ('ok', 'partial', 'replaced', 'denied') for t in results) != row['tool_errors']):
        raise ValueError('inconsistent committed outcomes')
    declared = worker_tools(row['client'])
    seen, actions = {}, []
    track_writes = row['client'] in WRITE_CLIENTS
    track_reads = row.get('study') in ('reading', 'parity')
    writes, read_calls = [], []
    for turn, event in enumerate(row['events'], 1):
        if row['client'] in LONG and event['projected'] and 'read_evidence' not in declared:
            declared.append('read_evidence')
        groups = event.get('call_groups')
        if not isinstance(groups, list) or len(groups) != len(event['tools']):
            raise ValueError('missing or inconsistent call groups')
        if track_writes:
            write_shapes = proposal_shapes(event, 'write', WRITE_SHAPES)
        if track_reads:
            read_shapes = proposal_shapes(event, 'read', READ_SHAPES)
        repeated = 0
        for name, group in zip(event['tools'], groups):
            if type(group) is not int or not 1 <= group <= len(seen) + 1:
                raise ValueError('invalid proposal identity')
            repeated += group in seen
            if seen.setdefault(group, name) != name:
                raise ValueError('proposal identity changed tools')
            if len(actions) == len(results):
                continue  # Rejected response or an unobserved suffix.
            result = results[len(actions)]
            if track_writes and name == 'write_file':
                writes.append((turn, next(write_shapes), result))
            if track_reads and name == 'read_file':
                read_calls.append((turn, next(read_shapes), result))
            if result != 'invalid' and name not in declared:
                raise ValueError('undeclared tool passed validation')
            if result not in ('invalid', 'denied') and result not in TOOL_RESULTS.get(name, ()):
                raise ValueError('outcome cannot belong to this tool')
            actions.append((turn, name, group, result))
        if event['repeated'] != repeated:
            raise ValueError('repeated proposal count differs from call groups')
    if len(actions) != len(results):
        raise ValueError('observation without proposal')

    executed = [(t, name, r) for t, name, _, r in actions if r not in ('invalid', 'denied')]
    validate_process_counts(row, executed)

    # A change in action after a read error does not prove recovery. Count
    # follow-up batches, not a speculative correspondence between file paths.
    failures = {t for t, name, r in executed if name == 'read_file' and r != 'ok'}
    reads = [r for _, name, r in executed if name == 'read_file']
    changes = [i for i, r in enumerate(results) if r in ('replaced', 'replaced_error')]
    commands = [(i, g, r) for i, (_, name, g, r) in enumerate(actions)
                if name == 'run_process' and r in ('ok', 'exit_nonzero')]
    last = changes[-1] if changes else len(actions)
    before = {g for i, g, _ in commands if i < last}
    reruns = [r for i, g, r in commands if i > last and g in before]
    return dict(**(write_metrics(writes) if track_writes else {}),
                **(read_metrics(read_calls) if track_reads else {}),
                **(reread_metrics(row['events'], actions) if row['client'] in LONG else {}),
                read_failures=len(reads) - reads.count('ok'),
                **{tag: reads.count(tag) for tag in READ_ERRORS},
                read_again=len({t for t, name, _ in executed if t - 1 in failures and name == 'read_file'}),
                process_next=len({t for t, name, _ in executed if t - 1 in failures and name == 'run_process'}),
                discovery=sum(name in ('find_paths', 'search_text') for _, name, _ in executed),
                partial=results.count('partial'),
                replacements=len(changes), uncertain=results.count('uncertain'),
                first_replacement=actions[changes[0]][0] if changes else 0,
                last_replacement=actions[last][0] if changes else 0,
                returned_after=int(any(i > last for i, _, _ in commands)),
                rerun_after=int(bool(reruns)), rerun_ok=int(bool(reruns) and reruns[-1] == 'ok'))


def load(paths, study=None):
    arms = STUDIES[study] if study else AGENTS
    tasks = tasks_for(study)
    expected = {(task, sample, client) for task in tasks for stage in ((study,) if study else ('pilot', 'cohort'))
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
        is_reference = reference(row)
        if row['client'].startswith('mu') and not is_reference:
            formats.add(measured)
        if study == 'budget' and measured:
            validate_candidate(row)
        elif measured and study not in MEASURED_STUDIES:
            validate_worker(row)
        if study == 'capture':
            validate_keep(row)
        record = trial(row)
        if record['cny'] is None or any(e.get('model') != 'deepseek-flash' for e in row['events']):
            raise ValueError('unexpected provider model or usage')
        if (study or measured) and not is_reference:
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
    return sorted(rows, key=lambda r: (list(tasks).index(r['task']), r['sample'], arms.index(r['client'])))


def inventory(study, records):
    """Audit per-task prefixes without converting partial work into a score."""
    if study in FROZEN:
        records = list(records)
        if any('resumed_from' in row for row in records):
            records = reconcile(study, records)
    return _inventory(study, records)


def interrupted(row):
    """Require matching last-attempt evidence before excluding a slot from scoring."""
    last = row['events'][-1]
    status, stop = last.get('status'), row['stop']
    if stop in ('invalid_metering', 'invalid_response'):
        if status != 200 or (stop == 'invalid_metering' and metered(last, row['client'])):
            raise ValueError('no corresponding provider failure on last attempt')
        return True
    if stop == 'response_capacity':
        matches = status == 200
    elif stop in ('transport', 'timeout'):
        matches = 'status' not in last
    elif type(status) is int and 300 <= status < 600:
        matches = stop == f'http_{status}'
    else:
        return False
    # A timeout, oversized reply or HTTP rejection precedes body parsing.
    envelope = {'utc', 'request_bytes', 'max_tokens', 'observations', 'reasoning_replays', 'summary', 'elapsed_ms', 'status'}
    if row.get('study') == 'reminder':
        envelope.add('reminder')
    if not matches or last.keys() - envelope:
        raise ValueError('stop reason does not match last attempt')
    return True


def _inventory(study, records):
    pending = {}
    for row in records:
        key = (row['task'], row['sample'], row['client'])
        if row.get('study') != study or key in pending:
            raise ValueError('wrong study or duplicate attempt')
        pending[key] = row
    slots = []
    for task, checksum in tasks_for(study).items():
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
            stopped = interrupted(row)
            if not stopped:
                trial(row)
            elif study in MEASURED_STUDIES and any(k in row for k in ('outcomes', 'dispatches', 'finish', 'chat_error')):
                raise ValueError('provider interruption conflicts with a terminal worker packet')
            priced = events[:-1] if stopped else events
            if study in MEASURED_STUDIES and any(not metered(e, client) for e in priced):
                raise ValueError('unmetered response before trial ended')
            if stopped and events[-1].get('status') == 200 and billable_usage(events[-1]):
                priced = events  # Unusable answers can still have independently verifiable usage.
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


def screen(control, candidate):
    """Screen two complete arms validated by load. Replication is a separate experiment."""
    def scores(group):
        passed = Counter()
        for row in group:
            passed[row['task']] += row['reward']
        return passed, sum(count == 3 for count in passed.values())

    base, base_perfect = scores(control)
    other, perfect = scores(candidate)
    wins = sum(other[t] > base[t] for t in base)
    losses = sum(other[t] < base[t] for t in base)
    passed = sum(base.values())
    delta = sum(other.values()) - passed
    verdict = 'keep'
    if delta >= 2 and wins > losses:
        verdict = 'retest_quality'
    elif delta == 0 and passed and perfect >= base_perfect:
        # With equal nonzero denominators, compare *all* spend directly.
        # The 10% boundary must survive conversion from the rounded CSV amounts.
        baseline = sum(Decimal(str(r['cny'])) for r in control)
        cost = sum(Decimal(str(r['cny'])) for r in candidate)
        if baseline > 0 and 10 * cost <= 9 * baseline:
            verdict = 'retest_cost'
    return dict(wins=wins, ties=len(base) - wins - losses, losses=losses, delta=delta,
                perfect_tasks=perfect, decision=verdict)


def csv_fields(rows, study):
    """Keep published layouts reproducible without dropping observed directory errors."""
    fields = dict.fromkeys(key for row in rows for key in row)
    # Earlier workers classified directory reads as open failures. Do not
    # publish a separate zero count that their traces could not establish.
    if not any(row.get('read_directory') for row in rows):
        fields.pop('read_directory', None)
    if study == 'progress':
        for key in write_metrics([]):
            if not key.startswith('invalid_write_'):
                fields.pop(key, None)
    if 'steps' not in fields:
        fields.pop('last_calls', None)
        if study not in ('budget', 'memory'):
            fields.pop('stop_cause', None)
    return fields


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
        writer = csv.DictWriter(file, fieldnames=csv_fields(rows, args.study), lineterminator='\n', extrasaction='ignore')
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
    for task in tasks_for(args.study):
        for client in arms:
            group = [r for r in rows if r['task'] == task and r['client'] == client]
            print(task, client, ''.join(str(r['reward']) for r in group),
                  'CNY', round(sum(r['cny'] for r in group), 8),
                  'truncated', total(r.get('truncated') for r in group),
                  'capacity stops', sum(map(capacity_stop, group)),
                  f'final replies with >{CHAT_MAX_ACTIONS} calls',
                  sum(r['last_calls'] is not None and r['last_calls'] > CHAT_MAX_ACTIONS for r in group))
    control = [r for r in rows if r['client'] == arms[0]]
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
        if 'early_length' in group[0]:
            for field in ('early_length', 'read_failures', *READ_ERRORS, 'read_again', 'process_next', 'discovery',
                          'partial', 'replacements', 'uncertain', 'returned_after', 'rerun_after', 'rerun_ok'):
                sums[field] = total(r[field] for r in group)
        if 'write_observations' in group[0]:
            sums.update({k: total(r[k] for r in group) for k in write_metrics([])})
            sums['writing_trials'] = sum(r['write_observations'] > 0 for r in group)
            sums['absolute_trials'] = sum(r['invalid_write_absolute_path'] > 0 for r in group)
        if 'read_observations' in group[0]:
            sums.update({k: total(r[k] for r in group) for k in read_metrics([])})
            sums['reading_trials'] = sum(r['read_observations'] > 0 for r in group)
            sums['invalid_read_trials'] = sum(r['read_invalid_turns'] > 0 for r in group)
        false_finish = sum(r['stop'] == 'complete' and not r['reward'] for r in group)
        seconds = sorted(r['seconds'] for r in group)
        print(client, sums, Counter(r['stop_cause'] for r in group), 'complete_but_failed', false_finish,
              'median_seconds', median(seconds), 'p95_seconds', seconds[(95 * len(seconds) - 1) // 100])
        if (args.study and len(tasks_for(args.study)) > 1 and client != arms[0]
                and client not in REFERENCE_ARMS.get(args.study, ())):
            print(client, 'vs', arms[0], screen(control, group))


if __name__ == '__main__':
    main()
