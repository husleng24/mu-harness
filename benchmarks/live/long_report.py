"""Audit paired Harbor artifacts offline. Keep every paid attempt, including incomplete positions."""
import argparse
import csv
import json
from pathlib import Path
import re
import sys

import long_trials
import report
import runner


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def collect(folder, preflight):
    """Copy only the runner identities, redacted controls, results and attempt journals."""
    identity = (folder / 'runner.txt').read_text().splitlines()
    worker, name = identity[-1].split()
    if name != 'build/mu-worker':
        raise ValueError('missing worker hash')
    record = dict(source=identity[0], upstream=identity[1], worker=worker,
                  controls=lines(folder / 'trials.jsonl'),
                  probe=json.loads((folder / 'preflight.json').read_text()),
                  synthetic=lines(folder / 'synthetic.jsonl'))
    trial = folder / 'paid.json'
    ledger = folder / 'ledger.jsonl'
    if preflight:
        if trial.exists() or ledger.exists():
            raise ValueError('unexpected paid artifacts')
    else:
        record['paid'] = json.loads(trial.read_text()) if trial.exists() and trial.stat().st_size else None
        record['ledger'] = lines(ledger) if ledger.exists() else []
    return record


def receipts(journal, row):
    """A write-ahead attempt with no returned receipt counts against the cap."""
    events = []
    for index in range(0, len(journal), 2):
        n = len(events) + 1
        if journal[index] != {'attempt': n} or n > 256:
            raise ValueError('missing, duplicate or excess attempt')
        if index + 1 == len(journal):
            events.append(None)
        else:
            event = dict(journal[index + 1])
            if event.pop('receipt', None) != n:
                raise ValueError('receipt for a different attempt')
            events.append(event)
    if row is not None and (None in events or events != row['events']):
        raise ValueError('trial differs from the attempt journal')
    return events


def inventory(task, client, record):
    probe, row = record['probe'], record['paid']
    events = receipts(record['ledger'], row)
    initial = probe['events'][0]['initial_sha256']
    if events and events[0] is not None and events[0].get('initial_sha256') != initial:
        raise ValueError('paid prompt differs from preflight')
    if any(not e or not runner.metered(e, client) for e in events[:-1]) or runner.peak_cny(events[:-1]) >= 10:
        raise ValueError('continued past the cost or metering stop')
    priced = [e for e in events if e is not None and runner.metered(e, client)]
    result = dict(task=task, client=client, valid=False, stop='missing_result', error=None, reward=None,
                  attempts=len(events), priced=len(priced), input=sum(e['input'] for e in priced),
                  hit=sum(e['hit'] for e in priced), output=sum(e['output'] for e in priced),
                  known_cny=round(sum(map(report.amount, priced)), 8), known_peak_cny=runner.peak_cny(priced),
                  seconds=None, agent_ms=None, delivery=None, f2p_passed=None, p2p_passed=None,
                  last_argument_issue=None, last_argument_index=None, last_argument_tool=None,
                  steps=None, proposed=None, executed=None, observations=None, tool_errors=None,
                  invalid=None, denied=None, truncated=None,
                  repeated=None, projections=None, lookups=None, read_ok=None, rereads=None,
                  rereads_in_window=None, rereads_without_write_or_process=None,
                  replacements=None, first_replacement=None, last_replacement=None, returned_after=None, rerun_ok=None)
    # This is a bridge observation about the last HTTP response. The worker
    # alone determines if a batch was accepted and how many actions ran.
    last = events[-1] if events else None
    if last and ('argument_issue' in last or 'argument_index' in last):
        tag, index, tools = last.get('argument_issue'), last.get('argument_index'), last.get('tools')
        if (tag not in ('not_string', 'escape', 'control', 'unterminated', 'extra', 'delimiter',
                        'syntax', 'unparsed', 'not_object')
                or not isinstance(tools, list) or type(index) is not int or not 0 <= index < len(tools)
                or not isinstance(tools[index], str) or tools[index] not in runner.TOOLS | {'read_evidence'}):
            raise ValueError('inconsistent last argument diagnostic')
        result.update(last_argument_issue=tag, last_argument_index=index, last_argument_tool=tools[index])
    if row is None:
        return result
    if ((row['task'], row['client'], row['sample'], row['checksum']) != (task, client, 1, probe['checksum'])
            or row['valid'] is not long_trials.completed(row)
            or (row['valid'] and row['reward'] not in (0, 1))
            or (events and len(priced) == len(events) and row.get('peak_cny') != result['known_peak_cny'])):
        raise ValueError('unexpected task, score, completion or cost')
    if task in runner.DEEP_SWE and not row['error']:
        _, new, existing = runner.DEEP_SWE[task]
        if (row['f2p_total'] != new or row['p2p_total'] != existing or not 0 <= row['f2p_passed'] <= new
                or not 0 <= row['p2p_passed'] <= existing
                or bool(row['reward']) != (row['f2p_passed'] == new and row['p2p_passed'] == existing)):
            raise ValueError('inconsistent independent test counts')
    for field in ('valid', 'error', 'reward', 'seconds', 'agent_ms', 'delivery', 'f2p_passed', 'p2p_passed'):
        result[field] = row.get(field)
    result['stop'] = report.stop_cause(row)
    if detail := runner.resource_details(row):
        if result['stop'] != 'session_resource':
            raise ValueError('resource diagnosis for a different stop')
        result.update(resource_stage=detail['stage'], resource_limit_bytes=detail['limit_bytes'],
                      resource_required_bytes=detail['required_bytes'])
    # A cost stop, failed transport or killed worker cannot certify actions
    # from proposals. Leave these cells empty rather than implying zero.
    # A resource failure between batches can still leave a complete
    # diagnostic packet. The frozen completion rule above never scores it.
    resource = (result['stop'] == 'session_resource' and not row['error'] and not row.get('cleanup_failed')
                and not row.get('tool_cleanup') and not row.get('observation_missing'))
    publish = 'outcomes' in row and (runner.finished(row) or resource)
    # A separate verifier or cleanup failure can suppress the metrics, but
    # cannot make a paid attempt compatible with pre-Host allocation failure.
    if publish or (detail and detail['stage'] == 'session_storage'):
        report.validate_trace(row)
    if publish:
        activity = report.activity_metrics(row)
        for field in ('steps', 'proposed', 'executed', 'observations', 'tool_errors', 'invalid', 'denied', 'truncated'):
            result[field] = row[field]
        result.update(repeated=sum(e['repeated'] for e in events), projections=sum(e['projected'] for e in events),
                      lookups=sum(e['tools'].count('read_evidence') for e in events))
        for field in ('read_ok', 'rereads', 'rereads_in_window', 'rereads_without_write_or_process',
                      'replacements', 'first_replacement', 'last_replacement', 'returned_after', 'rerun_ok'):
            result[field] = activity[field]
    elif (resource and detail) or (row['valid'] and row['stop'] != 'cost_budget'):
        raise ValueError('missing worker outcomes')
    return result


def audit(records, preflight=False):
    jobs = long_trials.plan()
    if (len(records) != len(jobs) or len({(r['source'], r['worker']) for r in records}) != 1
            or not re.fullmatch('[0-9a-f]{40}', records[0]['source'])
            or not re.fullmatch('[0-9a-f]{64}', records[0]['worker'])):
        raise ValueError('missing positions or inconsistent builds')
    initial = {}
    results = []
    for job, record in zip(jobs, records):
        task, client, probe = job['task'], job['client'], record['probe']
        long_trials.verify_controls(task, record['controls'])
        if record['upstream'] != job['ref'] or not long_trials.preflight_ok(task, client, probe):
            raise ValueError('wrong upstream or failed preflight')
        receipts(record['synthetic'], probe)
        report.validate_candidate(probe)
        report.activity_metrics(probe)
        digest = probe['events'][0]['initial_sha256']
        if not re.fullmatch('[0-9a-f]{64}', digest) or initial.setdefault(task, digest) != digest:
            raise ValueError('different initial requests in one pair')
        if not preflight:
            results.append(inventory(task, client, record))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='GitHub run download directory or saved JSONL')
    parser.add_argument('--preflight', action='store_true', help='audit a credential-free run')
    args = parser.parse_args()
    if args.source.is_dir():
        folders = [args.source / (j['task'] + '-' + j['client'] + '-1') for j in long_trials.plan()]
        if set(folders) != set(args.source.iterdir()):
            raise ValueError('unexpected or missing artifact')
        records = [collect(p, args.preflight) for p in folders]
        audit(records, args.preflight)
        for record in records:
            print(json.dumps(record, separators=(',', ':')))
    else:
        rows = audit(lines(args.source), args.preflight)
        if rows:
            # Preserve the exact historical header when no worker reported a stage.
            columns = dict.fromkeys(k for row in rows for k in row)
            out = csv.DictWriter(sys.stdout, fieldnames=columns, lineterminator='\n')
            out.writeheader()
            out.writerows(rows)


if __name__ == '__main__':
    main()
