"""Disjoint desktop intervals of a reconciled native trial. Never interpret them as pure network time."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import diagnostic_driver as driver
from goal.diagnostic_driver import v


def split(events, rows, votes, end):
    first = events[0]['reserved_ms']
    v.require(rows[0]['intent'].get('request') == 0 and votes['0']['confirmed_ms'] <= first,
              'opening outside expected position')
    result, seen = {}, {'0'}
    cursor, model = first, 0
    for item in rows[1:]:
        intent = item['intent']
        if intent['kind'] == 'model':
            v.require(model < len(events) and events[model]['id'] == intent['id'], 'wrong dispatch')
            event = events[model]
            mode, start, stop = 'model', event['reserved_ms'], event['settled_ms']
            v.require(stop <= item['at_ms'] <= end, 'unreleased model response')
            model += 1
        else:
            key = str(intent['request'])
            v.require(intent['kind'] == 'authorization' and key in votes and key not in seen, 'unknown vote')
            mode, start, stop = votes[key]['mode'], item['at_ms'], votes[key]['confirmed_ms']
            seen.add(key)
        v.require(cursor <= start <= stop <= end, 'overlapping or late intervals')
        span = result.setdefault(mode, dict(count=0, total_ms=0))
        span['count'] += 1
        span['total_ms'] += stop-start
        cursor = stop
    v.require(seen == votes.keys() and model == len(events), 'incomplete timing')
    return dict(total_ms=end-first, spans=result, other_ms=end-first-sum(r['total_ms'] for r in result.values()))


def check_history(position, trace, rows):
    # The full evidence review already verified the hosted receipt. Link that
    # public stream to this private journal before attributing any interval.
    native = trace['native']
    if position in v.MU_TRIALS:
        v.require(v.object_digest(rows) == native.get('intents_sha256'), 'different native run')
    else:
        v.require(native.get('client') == position.split('/')[-1].lower()
                  and v.canonical(rows) == v.canonical(trace.get('releases')), 'different CLI run')


def inspect(folder):
    _, plan, _, _, history = v._review(driver.ROOT)
    start = driver.load(folder, 'started.json')
    position, trial = start['position'], start['trial']
    v.require(position in v.ORDER, 'unregistered trial')
    entry, = [row for row in history if row[:2] == (position, trial) and not row[3]]
    name = position.lower().replace('/', '-')+f'-{trial}.json'
    data = v.artifact(driver.ROOT, 'evidence/trial-'+name, entry[2])
    trace = driver.load(driver.ROOT, data['trace'])
    book = driver.journal.Journal(folder.parent, plan)
    rows = [r for r in book.native_intents(position, trial=trial) if r['stream'] == trace['native']['stream']]
    v.require(v.object_digest(trace) == data['trace_sha256'], 'different run')
    check_history(position, trace, rows)
    report = split(data['events'], rows, trace['votes'], trace['ended_ms'])
    v.require(report['total_ms'] == data['elapsed_ms'], 'different trial time')
    return dict(position=position, trial=trial, trace_sha256=data['trace_sha256'], **report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    print(v.canonical(inspect(parser.parse_args().folder)))
