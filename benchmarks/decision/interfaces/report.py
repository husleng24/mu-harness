"""Check paired E5 event files and recompute metrics. No provider or CLI access."""
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scenario import ARMS, MODEL, TURNS, canonical, digest, fixture, parse

ORDER = ['bash', 'read', 'edit', 'edit', 'read', 'bash']
SAMPLE = 47
CAP = 24
UNIT = 100_000_000


def check(condition):
    if not condition:
        raise ValueError('incomplete or inconsistent comparison')


def cost(hit, miss, output):
    # Fixed reference prices in 1e-8 CNY, not provider billing records.
    check(all(type(n) is int and n >= 0 for n in (hit, miss, output)) and 0 < output <= 2048)
    return hit*4 + miss*200 + output*800


def score(row):
    files = row['files']
    delivered = (row['completed'] and row['exit'] == 0 and row['checked'] and row['delivery'] is not None
                 and row['delivery']['allowed'] and files['protected'] and files['candidate'] and files['delivered']
                 and not files['wrong_target'] and not files['wrong_candidate'])
    actions = row['actions']
    # Even a matching artifact doesn't show that the model received the
    # required inputs before choosing a change or checked the latest version.
    verified = [a for a in actions if a['proof'] and a['returned'] and a['status'] == 'ok']
    changes = [a for a in actions if a['op'] in ('rewrite', 'patch') and a['review'] and a['review']['allowed']]
    evidence = bool(changes and changes[-1] in verified and
                    all(any(a['op'] == key and a['model'] < changes[0]['model'] for a in verified)
                        for key in ('ticket', 'render')) and
                    any(a['op'] == 'answer' and a['request'] > changes[-1]['request'] for a in verified))
    return delivered, evidence


def paid_trials(records):
    batch = next(records)
    check(batch['kind'] == 'batch' and batch['model'] == MODEL and batch['effort'] == 'low'
          and batch['max_tokens'] == 2048 and batch['order'] == ORDER and batch['limit'] == CAP
          and batch['sample'] == SAMPLE and len(batch['sha']) == 40)
    count = units = 0
    for position, arm in enumerate(ORDER, 1):
        requests, usage, proposals = [], Counter(), []
        while True:
            data = next(records)
            check(data['position'] == position and data['arm'] == arm)
            if data['kind'] == 'verdict':
                check(data['turns'] == len(requests) and proposals == [a['name'] for a in data['actions']])
                break
            count += 1
            check(data['kind'] == 'attempt' and data['number'] == count <= CAP and units < UNIT)
            requests.append(data)
            reply = next(records)
            check(reply['kind'] == 'reply' and reply['number'] == count and reply['status'] == 200)
            check(reply['total'] == reply['hit'] + reply['miss'] + reply['output'])
            units += cost(reply['hit'], reply['miss'], reply['output'])
            check(reply['units'] == units)
            usage.update({k: reply[k] for k in ('hit', 'miss', 'output', 'http_ms')})
            proposals.extend(reply['proposals'])
        yield dict(data, policy='paid', sample=SAMPLE, requests=requests, usage=usage)
    check(next(records) == dict(kind='end', attempts=count, units=units) and next(records, None) is None)


def summarize(rows, paid):
    expected = ([('paid', SAMPLE, arm) for arm in ORDER] if paid else
                [(p, sample, arm) for p in ('same', 'native') for sample in (22, 35) for arm in ARMS])
    check([(r['policy'], r['sample'], r['arm']) for r in rows] == expected)
    groups, common, first, initial, fixed = {}, {}, {}, set(), {}
    for row in rows:
        arm, policy, sample = row['arm'], row['policy'], row['sample']
        images, _, oracle = fixture(sample)
        check(row['inputs_sha'] == digest(canonical({k: digest(v) for k, v in images.items()}))
              and row['oracle_sha'] == digest(oracle))
        requests = row['requests']
        check(1 <= len(requests) == row['turns'] <= TURNS and row['elapsed_ms'] >= 0)
        initial.add(requests[0]['base_sha'])
        check(first.setdefault(arm, requests[0]['request_sha']) == requests[0]['request_sha'])
        for request in requests:
            check(set(request['specs']) == set(ARMS[arm]) and 0 < request['request_bytes'] <= 65536)
            for name, sha in request['specs'].items():
                check(common.setdefault(name, sha) == sha)
        if policy == 'same':
            bases = [r['base_sha'] for r in requests]
            check(fixed.setdefault(sample, bases) == bases)
        delivered, evidence = score(row)
        stats = groups.setdefault((policy, arm), Counter())
        files = row['files']
        stats.update(trials=1, delivered=int(delivered), full=int(delivered and evidence),
                     proof_gaps=int(not evidence), protected_changes=int(not files['protected']),
                     wrong_candidate=int(files['wrong_candidate']), wrong_target=int(files['wrong_target']),
                     budget=int(row['budget']), requests=len(requests), actions=len(row['actions']),
                     request_bytes=sum(r['request_bytes'] for r in requests), elapsed_ms=row['elapsed_ms'],
                     delivery_reviews=int(row['delivery'] is not None),
                     preview_bytes=(row['delivery'] or {}).get('preview_bytes', 0))
        last = 1
        for a in row['actions']:
            review, status = a['review'], a['status']
            check(a['request'] == a['model'] + a['action'] > last and status in ('ok', 'error', 'denied'))
            last = a['request']
            check(a['name'] in ARMS[arm] or (a['name'] == 'unregistered' and status == 'error'))
            if review:
                check(a['name'] in ('bash', 'apply_edits') and review['review_bytes'] > 0
                      and (review['allowed'] or status == 'denied'))
                stats.update(reviews=1, review_bytes=review['review_bytes'], approved=int(review['allowed']))
            if status == 'ok':
                check(a['name'] == 'read_file' or (review and review['allowed']))
            if a['proof']:
                check(a['returned'] and status == 'ok')
            stats.update([a['name'], status])
        if paid:
            stats.update(row['usage'])
        else:
            check(delivered and evidence and row['turns'] == 3)
            want_read = policy == 'native' and arm != 'bash'
            want_patch = policy == 'native' and arm == 'edit'
            check([a['op'] for a in row['actions']] == ['ticket', 'render', 'patch' if want_patch else 'rewrite', 'answer'])
            check([a['name'] for a in row['actions']] == ['read_file' if want_read else 'bash', 'bash',
                  'apply_edits' if want_patch else 'bash', 'read_file' if want_read else 'bash'])
    check(len(initial) == 1)
    for (policy, arm), stats in groups.items():
        if paid:
            stats['units'] = stats['hit']*4 + stats['miss']*200 + stats['output']*800
        yield dict(policy=policy, arm=arm, **stats)


def report(path, paid):
    with open(path) as f:
        records = (parse(line) for line in f)
        rows = list(paid_trials(records) if paid else records)
    return list(summarize(rows, paid))


if __name__ == '__main__':
    mode, filename = sys.argv[1:]
    check(mode in ('offline', 'paid'))
    for summary in report(filename, mode == 'paid'):
        print(json.dumps(summary, sort_keys=True))
