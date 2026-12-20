"""Reconcile redacted synthetic delivery records against controls and write-ahead receipts."""
import json
import re

import delivery_trials as study
import report
from trial_archive import publish, reconcile


def controls(folder):
    return dict(controls=json.loads((folder / 'preflight.json').read_text()))


def attempts(journal, row, initial, *, requests=study.REQUESTS, peak=study.PEAK):
    events, usage = reconcile(journal, row, initial, study.CLIENT, requests=requests, peak=peak)
    if row and not row['error']:
        if (not events or usage['priced'] != len(events)
                or row['stop'] == 'cost_budget' and usage['known_peak_cny'] < peak
                or row['stop'] == 'request_budget' and len(events) != requests):
            raise ValueError('unmetered result or inconsistent budget stop')
    return usage


def result(record, blank, score, *, requests, peak):
    """Publish the paid position only after matching its controls, receipts and independent score."""
    paid = record['paid']
    initial = blank['events'][0]['initial_sha256']
    usage = attempts(record['ledger'], paid, initial, requests=requests, peak=peak)
    row = dict(task=blank['task'], arm=blank['arm'], reward=None, stop='missing_result', error=None, **usage)
    if paid is None:
        return row
    if (any(paid[key] != blank[key] for key in ('task', 'arm', 'client', 'base', 'image', 'checksum'))
            or paid.get('parent') != blank.get('parent') or paid['reward'] != score(paid)):
        raise ValueError('different task, arm, build or score')
    row.update(reward=paid['reward'], error=paid['error'], stop=report.stop_cause(paid))
    if 'checks' in blank:
        row['checks'] = '|'.join(f"{c['turn']}-{c['result']}" for c in paid['checks'])
    row.update(**paid['state'], agent_ms=paid['agent_ms'], seconds=paid['seconds'])
    if paid['reward'] is not None and 'steps' in paid:
        row.update(repeated=sum(e['repeated'] for e in paid['events']),
                   projections=sum(e['projected'] for e in paid['events']))
        for key in ('steps', 'proposed', 'executed', 'observations', 'tool_errors', 'invalid',
                    'denied', 'truncated', 'nonzero', 'launch', 'timeouts'):
            row[key] = paid[key]
    return row


def audit(records, preflight=False):
    jobs = study.plan()
    if (len(records) != len(jobs) or len({r['source'] for r in records}) != 1
            or not re.fullmatch('[0-9a-f]{40}', records[0]['source'])):
        raise ValueError('missing positions or inconsistent revisions')
    rows = []
    for job, record in zip(jobs, records, strict=True):
        task, arm = job['task'], job['client']
        if record['worker'] != study.INPUTS['worker'] or record['upstream'] != job['ref']:
            raise ValueError('wrong worker or descriptor revision')
        study.require_controls(task, arm, record['controls'])
        if preflight:
            if 'paid' in record or 'ledger' in record:
                raise ValueError('unexpected paid data')
            continue
        rows.append(result(record, record['controls'][0], study.score, requests=study.REQUESTS, peak=study.PEAK))
    return rows


if __name__ == '__main__':
    publish(study.plan(), controls, audit)
