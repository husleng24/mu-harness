"""Reconcile redacted synthetic delivery records against controls and write-ahead receipts."""
import json
import re

import delivery_trials as study
import report
from trial_archive import publish, reconcile


def controls(folder):
    return dict(controls=json.loads((folder / 'preflight.json').read_text()))


def attempts(journal, row, initial):
    events, usage = reconcile(journal, row, initial, study.CLIENT, requests=study.REQUESTS, peak=study.PEAK)
    if row and not row['error']:
        if (not events or usage['priced'] != len(events)
                or row['stop'] == 'cost_budget' and usage['known_peak_cny'] < study.PEAK
                or row['stop'] == 'request_budget' and len(events) != study.REQUESTS):
            raise ValueError('unmetered result or inconsistent budget stop')
    return usage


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
        initial = study.require_controls(task, arm, record['controls'])
        if preflight:
            if 'paid' in record or 'ledger' in record:
                raise ValueError('unexpected paid data')
            continue
        paid = record['paid']
        usage = attempts(record['ledger'], paid, initial)
        result = dict(task=task, arm=arm, reward=None, stop='missing_result', error=None, **usage)
        rows.append(result)
        if paid is None:
            continue
        if (any(paid[key] != record['controls'][0][key] for key in ('task', 'arm', 'client', 'base', 'image', 'checksum'))
                or paid['reward'] != study.score(paid)):
            raise ValueError('different task, arm, build or score')
        result.update(reward=paid['reward'], error=paid['error'], stop=report.stop_cause(paid),
                      checks='|'.join(f"{c['turn']}-{c['result']}" for c in paid['checks']),
                      **paid['state'], agent_ms=paid['agent_ms'], seconds=paid['seconds'])
        if paid['reward'] is not None and 'steps' in paid:
            result.update(repeated=sum(e['repeated'] for e in paid['events']),
                          projections=sum(e['projected'] for e in paid['events']))
            for key in ('steps', 'proposed', 'executed', 'observations', 'tool_errors', 'invalid',
                        'denied', 'truncated', 'nonzero', 'launch', 'timeouts'):
                result[key] = paid[key]
    return rows


if __name__ == '__main__':
    publish(study.plan(), controls, audit)
