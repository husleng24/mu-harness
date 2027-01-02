"""Measure model-visible evidence across real CLI memory cuts, without a network.

Three successful reads, then inspect the fourth Chat request. A missing target
line is a measurement, not a protocol failure. Use the advertised reference to
verify that an omitted observation can still be retrieved. The short range and
named controls deliberately use knowledge of the target. No edits or shell.
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from delivery import daily
sys.path.insert(0, str(daily.ROOT/'benchmarks/decision'))
from repository import propose
from terminal import interact


# A literal fragment from the implementation, a matching identifier for the
# positive control, then two other files an investigator might consult.
CASES = {
    'A1': ('app/options.c', '&o.steps', 'steps', 'app/options.h', 'app/tui/setup.h'),
    'A2': ('app/runtime/client.py', 'for old, new in spec', 'old',
           'app/runtime/check_delivery.py', 'app/runtime/check_execution.py'),
    'A3': ('app/cli/run.c', '(int)run->kind, (int)run->error', 'stage', 'app/cli/run.h', 'tests/test_run.c'),
    'B1': ('app/coding/activity.c', 'applied=%s durable=%s', 'applied',
           'app/coding/activity.h', 'benchmarks/delivery/receipts.py'),
    'B2': ('app/cli/run.c', 'ch == 127', 'ch', 'app/cli/run.h', 'tests/test_run.c'),
    'B3': ('app/tui/input.c', '[1~', 'MU_KEY_HOME', 'app/tui/input.h', 'tests/test_tui_input.c'),
}
FIRST = 'PUBLIC_OBSERVATION_01'
LAST = 'PUBLIC_OBSERVATION_03'


def measure(peer, source, label, mode):
    target, marker, identifier, *others = CASES[label]
    task = daily.job_for(label+'-mu', source, live=True)['task']
    options = []
    offset, length = 0, 24576
    if mode == 'named':
        task += ' `'+identifier+'`'
    elif mode == 'range':
        offset, length = source[target][1].index(marker.encode()), 128
    elif mode in ('keep', 'capacity', 'native'):
        options = ['--memory', mode]
    elif mode != 'decision':
        raise ValueError(mode)
    reads = [(target, offset, length)] + [(path, 0, 24576) for path in others]
    result = {}

    def respond(body, turn):
        messages = body['messages']
        if json.loads(messages[1]['content'])['task'] != task:
            raise ValueError('task drift')
        last = messages[-1]
        if turn in (1, 2, 3):
            current = json.loads(last['content'])
            if last['role'] == 'user':
                current = current['records'][-1]
            data = json.loads(current['output'])
            path, start, size = reads[turn-1]
            if (current['status'] != 'ok' or data['path'] != path
                    or data['content'].encode() != source[path][1][start:start+size]):
                raise ValueError('missing expected read')
            if turn == 1 and marker not in data['content']:
                raise ValueError('target never observed')
        if turn < 3:
            path, start, size = reads[turn]
            text = propose('read_file', dict(path=path, offset=start, length=size))
            note = (FIRST+'\n', '', LAST+'\n')[turn]
            return dict(text=note+text), None
        if turn == 3:
            visible = ' '.join(m.get('content') or '' for m in messages[2:])
            result.update(line=marker in visible, first=FIRST in visible, last=LAST in visible)
            if mode in ('keep', 'capacity', 'native'):
                if last['role'] != 'tool' or not result['line'] or not result['first']:
                    raise ValueError('native continuation lost a successful observation')
            else:
                view = json.loads(last['content'])
                summary = json.loads(view['derived_summary'])
                key = f'read_file {target} @{offset}+{length}'
                state, = [s for s in summary['states'] if s['key'] == key]
                ref = dict(source_revision=view['source_revision'], record=state['record'])
                return dict(text=propose('read_evidence', ref)), None
        if turn == 4:
            projection = json.loads(last['content'])
            receipt = projection['records'][-1]
            if receipt['status'] != 'ok' or marker not in receipt['output']:
                raise ValueError('failed to retrieve the original observation')
            result['lookup'] = True
        return dict(text='end'), None

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        for name in ['AGENTS.md', target, *others]:
            (work/name).parent.mkdir(parents=True, exist_ok=True)
            (work/name).write_bytes(source[name][1])
        run = interact([peer, 'run', '--model', 'deepseek-flash', '--provider', 'deepseek',
                        '--reasoning-effort', 'high', '--max-tokens', '65536',
                        '--workspace', str(work), '--allow-read', '--requests', '6', '--steps', '48',
                        *options, '--', task], respond, lambda _: False, chat=True, commentary=True)
    policy = "decision" if mode in ("range", "named") else mode
    if f"memory={policy} " not in run["diagnostic"]:
        raise ValueError("unexpected context policy")
    if (run['exit'] or run['error'] or run['answer'] != 'end' or run['reviews']
            or not result.get('last') or (mode not in ('keep', 'capacity', 'native') and not result.get('lookup'))):
        raise ValueError('unexpected peer result')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('peer', type=Path)
    parser.add_argument('--capacity', action='store_true', help='also check the new Chat capacity policy')
    parser.add_argument('--native', action='store_true', help='also check measured Flash history')
    args = parser.parse_args()
    source = daily.inputs('A1')
    modes = ['decision', 'range', 'named', 'keep']
    if args.capacity:
        modes.append('capacity')
    if args.native:
        modes.append('native')
    for label in CASES:
        print(label, {mode: measure(args.peer.resolve(), source, label, mode) for mode in modes})
