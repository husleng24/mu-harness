"""Audit one closed native attempt using only digests and its original private display checkpoints."""
import argparse
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from diagnosis.diagnose import repetitions
from goal import diagnostic_driver as driver, hosted_proof
from goal.diagnostic_driver import v


def repeated(turns, reviews):
    """Compare to the nearest identical function proposal. Summaries and reasoning remain unknown."""
    v.require(type(turns) is list, 'expected a complete list of decisions')
    results, observations, displayed = [], {}, {}
    for turn, view in zip(turns, reviews, strict=True):
        decision = turn['request']
        v.require(decision not in displayed and turn['event_id'] == view['grant']['id'], 'wrong display checkpoint')
        displayed[decision] = shown = set()
        for item in view['visible']:
            key = item['request']
            v.require(key < decision and key not in shown and observations.get(key) == item,
                      'different displayed observation')
            shown.add(key)
        for call in turn['calls']:
            output = call.get('visible_output_sha256')
            if output:
                n = call['observation']
                v.require(n not in observations and n > decision, 'duplicate observation')
                observations[n] = dict(request=n, output_sha256=output, status=call['status'])
    for origin, previous, decision, call in repetitions(turns):
        source = previous['observation']
        prior = previous.get('visible_output_sha256')
        output = call.get('visible_output_sha256')
        results.append(dict(decision=decision, origin=origin, previous=source,
                            previous_status=previous['status'], status=call['status'],
                            visible=None if origin == decision or source is None else source in displayed[decision],
                            same_output=prior == output if prior and output else None))
    return results


def inspect(folder):
    root = driver.ROOT
    _, _, _, _, history = v._review(root)
    start = driver.load(folder, 'started.json')
    position, number = start['position'], start['trial']
    v.require(position in v.DIAGNOSTICS, 'not a diagnostic')
    entry, = [row for row in history if row[:2] == (position, number) and not row[3]]
    name = position.lower().replace('/', '-')+f'-{number}.json'
    data = v.artifact(root, 'evidence/trial-'+name, entry[2])
    trace = driver.load(root, data['trace'])
    receipt = driver.load(folder, 'private.json')
    driver.check_reviews(folder, receipt, trace)
    _, task, version = position.split('/')
    proof = driver.load(root, hosted_proof.path(task, version, number))
    v.require(v.object_digest(trace) == data['trace_sha256'] and v.object_digest(proof) == data['proof_sha256']
              and start['run'] == proof['ready']['run']
              and v.object_digest(receipt['grants']) == proof['grants_sha256']
              and v.object_digest(receipt['votes']) == proof['votes_sha256'], 'different private trial')
    views = [driver.load(folder, f'review-{n+1:02d}.json') for n in range(len(trace['turns']))]
    rows = repeated(trace['turns'], views)
    v.require(len(rows) == sum(e['repeated'] for e in data['events']), 'repetition count drift')
    counts = Counter((r['previous_status'], r['visible'], r['same_output']) for r in rows)
    return dict(position=position, trial=number, trace_sha256=data['trace_sha256'],
                comparisons_sha256=v.object_digest(rows), total=len(rows), first=rows[0] if rows else None,
                counts=[dict(previous_status=s, visible=shown, same_output=equal, count=n)
                        for (s, shown, equal), n in counts.items()])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    print(v.canonical(inspect(args.folder)))
