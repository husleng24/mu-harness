"""Archive paired jobs and reconcile receipts before publishing an offline table."""
import argparse
import csv
import json
from pathlib import Path
import sys

import report
import runner


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def collect(folder, preflight, controls):
    """Copy only the runner identities, redacted controls, results and attempt journals."""
    identity = (folder / 'runner.txt').read_text().splitlines()
    if len(identity) < 3:
        raise ValueError('missing runner identities')
    worker, name = identity[-1].split()
    if name != 'build/mu-worker':
        raise ValueError('missing worker hash')
    record = dict(source=identity[0], upstream=identity[1], worker=worker, **controls(folder))
    trial = folder / 'paid.json'
    ledger = folder / 'ledger.jsonl'
    if preflight:
        if trial.exists() or ledger.exists():
            raise ValueError('unexpected paid artifacts')
    else:
        record['paid'] = json.loads(trial.read_text()) if trial.exists() and trial.stat().st_size else None
        record['ledger'] = lines(ledger) if ledger.exists() else []
    return record


def receipts(journal, row, limit=256):
    """A write-ahead attempt with no returned receipt counts against the cap."""
    events = []
    for index in range(0, len(journal), 2):
        n = len(events) + 1
        if journal[index] != {'attempt': n} or n > limit:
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


def reconcile(journal, row, initial, client, *, requests, peak):
    """Count every send, but price only unambiguous receipts, including failed trials."""
    events = receipts(journal, row, requests)
    if events and events[0] is not None and events[0].get('initial_sha256') != initial:
        raise ValueError('paid prompt differs from preflight')
    if any(not e or not runner.metered(e, client) for e in events[:-1]) or runner.peak_cny(events[:-1]) >= peak:
        raise ValueError('continued past the cost or metering stop')
    priced = [e for e in events if e and runner.metered(e, client)]
    return events, dict(attempts=len(events), priced=len(priced), input=sum(e['input'] for e in priced),
                        hit=sum(e['hit'] for e in priced), output=sum(e['output'] for e in priced),
                        known_cny=round(sum(map(report.amount, priced)), 8), known_peak_cny=runner.peak_cny(priced))


def publish(jobs, controls, audit):
    """Accept exactly one artifact per planned position. Recheck archives on every replay."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='GitHub run download directory or saved JSONL')
    parser.add_argument('--preflight', action='store_true', help='audit a credential-free run')
    args = parser.parse_args()
    if args.source.is_dir():
        folders = [args.source / (j['task'] + '-' + j['client'] + '-1') for j in jobs]
        if set(folders) != set(args.source.iterdir()):
            raise ValueError('unexpected or missing artifact')
        records = [collect(p, args.preflight, controls) for p in folders]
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
