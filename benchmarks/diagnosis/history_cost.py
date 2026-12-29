"""Offline current-view control on the real Chat entry. No model, credentials or external task."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/'decision')]
from pressure import parse_log
from diagnose import digest, require
from agent import interact
from chat_budget import CAPACITY, history, chat_line, propose

TASK = ('Start with first. Follow the first line to the next file, one file per turn until end. '
        'Read each file once. Report the last lines of the original and final files joined with a slash.')


def choose(body, batch):
    """Only the current request can supply the next path, historical reference or answer."""
    projected, raw, native = history(body)
    require(all(item['status'] == 'ok' for item in raw+native), 'unsuccessful observation')
    files = [json.loads(item['output']) for item in raw+native]
    paths = {item['path']: item['content'] for item in files}
    if 'end' not in paths:
        current = files[-batch]['content'].splitlines()[0] if files else 'first'
        require(current in ('first', 'middle', 'end'), 'unknown next group')
        calls = [propose('read_file', dict(path=current+(str(i) if i else ''), offset=0, length=16384))
                 for i in range(batch)]
        return 'read_file', ''.join(calls)
    if 'first' in paths:
        original = paths['first']
    else:
        view = json.loads(projected[0]['derived_summary'])
        entry, = [s for s in view['states'] if s['key'] == 'read_file first @0+16384']
        _, inline, original = entry['last'].partition(' text=')
        if not inline:
            query = dict(source_revision=view['source_revision'], record=entry['record'])
            return 'read_evidence', propose('read_evidence', query)
    return 'answer', original.splitlines()[-1]+'/'+paths['end'].strip()


def observe(peer, *, keep=None, requests=4, width=16384, word='KITE', batch=1, padding=0, windows=None):
    task = TASK
    require(batch in (1, 8), 'unknown batch width')
    if batch > 1:
        task = task.replace('one file per turn', 'one group per turn')
        task += ' Also read seven numbered siblings of each path in the same batch.'
    command = [peer, 'run', '--provider', 'deepseek', '--model', 'local', '--reasoning-effort', 'high',
               '--allow-read', '--steps', '70', '--requests', str(requests), '--max-tokens', '16384']
    if keep is not None:
        command += ['--memory-keep-groups', str(keep)]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        first = 'middle\n'+'.'*(width-8-len(word))+'\n'+word
        require(len(first) == width, 'bad synthetic range')
        for name, content in [('first', first), ('middle', 'end\n'), ('end', 'OAK\n')]:
            (root/name).write_text(content)
            for i in range(1, batch):
                length = width + (padding if name == 'end' and i == batch-1 else 0)
                (root/(name+str(i))).write_text('.'*length)

        def decide(body, turn):
            if windows is not None:
                projected, raw, native = history(body)
                mark = {k: projected[0][k] for k in ('first_record', 'source_revision')} if projected else {}
                windows.append(dict(mark, count=len(raw)+len(native)))
            action, text = choose(body, batch)
            return dict(action=action, text=text), None

        out = interact(command+['--workspace', root, '--', task], decide, True, chat_line)
    require(out['error'] is None, 'synthetic transport failed')
    turns = parse_log(out['diagnostic'])
    inputs = out['trace']
    for t, sent in zip(turns, inputs):
        n = {'answer': 0, 'read_evidence': 1, 'read_file': batch}[sent['action']]
        require(len(t['calls']) == n and all(c['status'] == 'ok' for c in t['calls']),
                'unexpected action or failed read')
    for previous, sent in zip(turns, inputs[1:]):
        _, raw, native = history(json.loads(sent['request']))
        calls = previous['calls']
        reports = (raw+native)[-len(calls):]
        require(calls and len(reports) == len(calls), 'missing prior results')
        for call, report in zip(calls, reports):
            output = report['output'].encode()
            require(report['status'] == call['status'] and len(output) == call['output_bytes'],
                    'different result')
            call['visible_output_sha256'] = digest(output)
    if out['exit'] == 0 and out['answer'] == word+'/OAK':
        stop = 'answered'
    elif out['exit'] == 1 and out['answer'] == CAPACITY and len(inputs) < requests:
        require(turns[-1]['decision'] == 3 and not turns[-1]['calls']
                and 'host_error=0 stage=4 has_finish=1 finish=3' in out['diagnostic'], 'missing local stop')
        stop = 'request_capacity'
    else:
        require(out['exit'] == 1 and not out['answer'] and len(inputs) == requests
                and 'host_kind=1 host_error=7 stage=5 has_finish=0 finish=-1' in out['diagnostic'],
                'unexplained termination')
        stop = 'budget'
    require(len(turns) == len(inputs)+int(stop == 'request_capacity'), 'missing decision')
    return dict(keep=keep, requests=requests, width=width, batch=batch, stop=stop, answer=out['answer'],
                actions=[t['action'] for t in inputs], sizes=[t['bytes'] for t in inputs],
                inputs=[digest(t['request'].encode()) for t in inputs], observations=turns)


def check(peer):
    rows = dict(default=observe(peer), two=observe(peer, keep=2), three=observe(peer, keep=3),
                changed=observe(peer, keep=3, word='DUSK'), small=observe(peer, width=64),
                extra=observe(peer, requests=5), wide_two=observe(peer, keep=2, width=12288, batch=8, requests=5),
                wide_three=observe(peer, keep=3, width=12288, batch=8, requests=5))
    proof = dict(synthetic=True, peer_sha256=digest(peer.read_bytes()), rows=rows)
    review(proof)
    return proof


def review(proof):
    """Audit the same observations offline, including the counterexample to a larger window."""
    from verify_goal import canonical, fingerprint
    fingerprint(proof['peer_sha256'])
    rows = proof['rows']
    settings = dict(default=(None, 4, 16384, 1), two=(2, 4, 16384, 1), three=(3, 4, 16384, 1),
                    changed=(3, 4, 16384, 1), small=(None, 4, 64, 1), extra=(None, 5, 16384, 1),
                    wide_two=(2, 5, 12288, 8), wide_three=(3, 5, 12288, 8))
    require(proof['synthetic'] is True and set(rows) == set(settings), 'incorrect control scope')
    for key, expected in settings.items():
        row = rows[key]
        require(canonical([row[k] for k in ('keep', 'requests', 'width', 'batch')]) == canonical(expected)
                and len(row['inputs']) == len(row['sizes']) == len(row['actions']) <= row['requests'],
                'different control inputs')
        for value in row['inputs']:
            fingerprint(value)
    two, three = rows['two'], rows['three']
    require(rows['default'] == dict(two, keep=None) and two['stop'] == 'budget'
            and two['actions'] == ['read_file']*3+['read_evidence']
            and two['observations'][-1]['calls'][0]['output_bytes'] == two['observations'][0]['calls'][0]['output_bytes']
            and three['inputs'][:3] == two['inputs'][:3] and three['inputs'][3] != two['inputs'][3]
            and three['actions'] == ['read_file']*3+['answer'], 'inconsistent short pair')
    for key in ('extra', 'wide_two'):
        calls = rows[key]['observations']
        require(calls[0]['calls'][0]['visible_output_sha256'] == calls[3]['calls'][0]['visible_output_sha256'],
                'different historical read')
    require(rows['extra']['inputs'][:4] == two['inputs'] and rows['changed']['answer'] == 'DUSK/OAK'
            and rows['small']['actions'] == three['actions']
            and all(rows[k]['answer'] == 'KITE/OAK' for k in ('three', 'extra', 'small', 'wide_two')),
            'unsupported recovery or stale answer')
    require(rows['wide_three']['stop'] == 'request_capacity'
            and rows['wide_three']['inputs'] == rows['wide_two']['inputs'][:3]
            and all(len(t['calls']) == 8 for k in ('wide_two', 'wide_three') for t in rows[k]['observations'][:3]),
            'missing width counterexample')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('peer', type=Path)
    print(json.dumps(check(cli.parse_args().peer.resolve()), sort_keys=True, separators=(',', ':')))
