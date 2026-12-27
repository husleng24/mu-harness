"""Measure R40 C through the same public Chat peer as B. No provider, ledger or sealed data."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import history_cost as control
from diagnose import digest, require


def measure(peer):
    observe = control.observe
    rows = dict(default=observe(peer), fixed=observe(peer, keep=2), three=observe(peer, keep=3),
                changed=observe(peer, word='DUSK'), small=observe(peer, width=64),
                wide=observe(peer, width=12288, batch=8, requests=5),
                wide_three=observe(peer, keep=3, width=12288, batch=8, requests=5))
    edges = []
    for width, batch, padding, keep in [(8124, 1, 0, 2), (8125, 1, 0, 3), (2906, 8, 1, 3), (2906, 8, 2, 2)]:
        windows = []
        def sample(groups):
            return observe(peer, keep=groups, requests=5, width=width, batch=batch, padding=padding,
                           windows=windows if groups is None else None)
        point = sample(None)
        groups = [sum(call['output_bytes'] for call in turn['calls']) for turn in point['observations'][:3]]
        fixed = sample(keep)
        require(point['inputs'][:4] == fixed['inputs'][:4] and point['actions'] == fixed['actions']
                and point['answer'] == fixed['answer'] == 'KITE/OAK', 'wrong default selection')
        if padding == 2:
            require(point['inputs'][4] != fixed['inputs'][4], 'stuck at the old cut')
        else:
            require(point == dict(fixed, keep=None), 'unexpected later change')
        edges.append(dict(groups=groups, keep=keep, inputs=point['inputs'], windows=windows, stop=point['stop']))
    return dict(synthetic=True, peer_sha256=digest(peer.read_bytes()), rows=rows, edges=edges)


def compare(b, c):
    control.review(b)
    require(c['synthetic'] is True and c['peer_sha256'] != b['peer_sha256'], 'missing candidate peer')
    edges = c['edges']
    require([e['keep'] for e in edges] == [2, 3, 3, 2]
            and [e['groups'][0] for e in edges[:2]] == [8192, 8193]
            and [sum(e['groups']) for e in edges[2:]] == [65536, 65537]
            and all(e['stop'] == 'answered' for e in edges)
            and [e['windows'][3]['count'] for e in edges] == [2, 3, 24, 16]
            and edges[-1]['windows'][3:] == [dict(count=16, first_record=18, source_revision=52),
                                              dict(count=17, first_record=18, source_revision=55)],
            'unchecked window boundaries')
    a, z = b['rows'], c['rows']
    require(z['default']['inputs'][:3] == a['default']['inputs'][:3] and
            z['fixed'] == a['two'] and z['three'] == a['three'] and z['wide_three'] == a['wide_three'],
            'incomparable input or different explicit options')
    short = z['default'] == dict(a['three'], keep=None)
    wide = z['wide'] == dict(a['wide_two'], keep=None)
    small = z['small'] == a['small']
    changed = z['changed'] == dict(a['changed'], keep=None)
    return dict(counterexample=short, positive=wide and small, reverse=changed and z['fixed']['stop'] == 'budget')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('peer', type=Path)
    result = measure(cli.parse_args().peer.resolve())
    print(json.dumps(result, sort_keys=True, separators=(',', ':')))
