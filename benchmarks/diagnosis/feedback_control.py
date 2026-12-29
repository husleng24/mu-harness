"""Exercise both actual frozen Chat serializers with fixed public, synthetic read widths."""
import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent/'decision')]
from goal import native_feedback
from goal.journal import v
from chat_budget import chat_line, history, interact, propose


def run(peer, widths, extended):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        command = [peer, 'run', '--provider', 'deepseek', '--model', 'local', '--reasoning-effort', 'high',
                   '--allow-read', '--steps', '70', '--requests', '70', '--max-tokens', '16384',
                   '--workspace', root, '--', 'public']

        def decide(body, turn):
            if turn == len(widths):
                return dict(text='done'), None
            size, n = widths[turn]
            calls = []
            for i in range(n):
                name = f'{turn}-{i}'
                (root/name).write_text('x'*size)
                calls.append(propose('read_file', dict(path=name, offset=0, length=16384)))
            return dict(text=''.join(calls)), None

        data = interact(command, decide, True, chat_line)
        v.require(data['exit'] == 0 and data['answer'] == 'done' and len(data['trace']) == len(widths)+1,
                  'incomplete synthetic run')
    previous, model, votes = None, 0, {}
    windows, rejected = [], []
    for i, step in enumerate(data['trace'], 1):
        raw = step['request'].encode()
        projected, rows, native = history(json.loads(raw))
        v.require(all(r['status'] == 'ok' for r in rows+native), 'failed read')
        windows.append([projected[0][k] for k in ('first_record', 'source_revision')] if projected else None)
        native_feedback.check(raw, b'public', previous, model, votes, extended=extended)
        try:
            native_feedback.check(raw, b'public', previous, model, votes)
        except ValueError:
            rejected.append(i)
        model += 1+len(votes)
        previous = json.loads(chat_line(step['text'], i))['choices'][0]['message']
        votes = {j+1: True for j in range(len(previous.get('tool_calls', [])))}
    # A successful decision activates a snapshot exactly when the serializer
    # saw a projection. The initial unprojected history has generation zero.
    expected = (str(sum(w is not None for w in windows)), str(len(windows)))
    counters = re.findall(r'^memory=decision generation=(\d+) main_dispatches=(\d+) ', data['diagnostic'], re.M)
    v.require(counters == [expected], 'different terminal generation')
    return dict(windows=windows, fixed_rejected=rejected, admitted=len(windows))


def check(b, c):
    results = {}
    for version, peer in [('B', b), ('C', c)]:
        extended = version == 'C'
        projected = run(peer, [(40, 1), (40, 1), (40, 1), (40, 2), (4600, 4), (40, 4), (3500, 3)], extended)
        ordinary = run(peer, [(10000, 1), (40, 1), (40, 1)], extended)
        v.require(projected['windows'] == [None, None, None, [4, 10], [7, 15], [10, 24], [15, 33],
                                           [15 if extended else 24, 40]]
                  and ordinary['windows'] == [None, None, None, None if extended else [4, 10]]
                  and projected['fixed_rejected'] == ([8] if extended else [])
                  and ordinary['fixed_rejected'] == ([4] if extended else []), 'unexpected feedback control')
        results[version] = dict(projected=projected, ordinary=ordinary)
    return dict(synthetic=True, model_requests=0, controls=results)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('b', type=Path)
    cli.add_argument('c', type=Path)
    args = cli.parse_args()
    print(v.canonical(check(args.b.resolve(), args.c.resolve())))
