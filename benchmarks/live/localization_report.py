"""Cross-check the four HTTPX positions before any paid request and on every replay."""
import gzip
import json
from pathlib import Path
import re

import localization as study
from delivery_report import controls, result
from trial_archive import publish

LIVE_SOURCE = 'e8656e815619f8cd0bb3a45a6a628929b16d3929'


def cohort(records):
    jobs = study.plan()
    if (len(records) != len(jobs) or len({r['source'] for r in records}) != 1
            or not re.fullmatch('[0-9a-f]{40}', records[0]['source'])):
        raise ValueError('missing or inconsistent localization runners')
    positions = {}
    for job, record in zip(jobs, records, strict=True):
        name = job['client']
        if record['worker'] != study.delivery.INPUTS['worker'] or record['upstream'] != job['ref']:
            raise ValueError('worker or upstream changed')
        inputs = study.require_controls(name, record['controls'])
        if not re.fullmatch('[0-9a-f]{40}', inputs['parent']) or not re.fullmatch('[0-9a-f]{64}', inputs['initial']):
            raise ValueError('malformed localization inputs')
        positions[name] = inputs
    for channel in study.ACTIVE:
        if positions[channel + '-named']['parent'] != positions[channel + '-locate']['parent']:
            raise ValueError('paired fixtures must have the same commit')
    if (positions['blue-locate']['parent'] == positions['gold-locate']['parent']
            or positions['blue-locate']['initial'] != positions['gold-locate']['initial']
            or len({p['initial'] for p in positions.values()}) != 3):
        raise ValueError('only the naming hint may change the first request')
    return positions


def frozen():
    with gzip.open(Path(__file__).parent / 'evidence/50609025736.jsonl.gz', 'rt') as source:
        return cohort([json.loads(line) for line in source])


def milestones(progress):
    """The first observed batch for each fact may differ from the final checkout."""
    def first(key, value):
        return next((s['turn'] for s in progress if s[key] == value), None)

    return dict(first_failed=first('kind', 'failed'),
                first_change=next((s['turn'] for s in progress if s['tree'] != 'base'), None),
                first_fixed=first('tree', 'fixed'), first_outside=first('tree', 'outside'),
                first_passed=first('kind', 'passed'), first_commit=first('kind', 'commit'),
                progress='|'.join(f"{s['turn']}-{s['kind']}-{s['tree']}" for s in progress))


def audit(records, preflight=False):
    if cohort(records) != frozen():
        raise ValueError('localization inputs differ from the frozen controls')
    if preflight:
        if any('paid' in r or 'ledger' in r for r in records):
            raise ValueError('expected credential-free controls')
        return []
    if records[0]['source'] != LIVE_SOURCE:
        raise ValueError('unexpected one-shot revision')
    rows = []
    for record in records:
        row = result(record, record['controls']['blank'], study.score, requests=study.REQUESTS, peak=study.PEAK)
        if row['reward'] is not None and 'steps' in row:
            row.update(milestones(record['paid']['progress']))
        rows.append(row)
    return rows


if __name__ == '__main__':
    publish(study.plan(), controls, audit)
