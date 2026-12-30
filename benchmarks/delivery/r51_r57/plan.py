"""Fixed A+B registration. This module cannot grant a scope or launch a trial."""
from pathlib import Path
import json
import isolate
import judge

BASE = '7d5a8252023108cf1425a02785053730987e2bc8'
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FACTS = {
    'C52':['source_links','authorized complete git grep hits with stable scope and version'],
    'C53':['read_reference','observed source bytes, range and current match or unknown'],
    'C54':['public_checks','separate versioned results for each specified check'],
    'C55':['failure_evidence','actual failed command and visible diagnostic or lookup state'],
    'C56':['historical_line','compressed referenced EOF tail only, retire on new read']
}
LIMITS = dict(scope='A+B', source='user /goal A+B, section 4.3', account='husleng24',
              service='GitHub Actions public standard ubuntu-24.04', repository=isolate.REPO,
              revisions=2, attempts=1, retention_days=1,
              refs=['bench/r51-*','bench/r57-*'], min_per_job={'51':[10,10],'57':[25]},
              disclose=['experimental code','synthetic fixtures','sanitized control results'],
              issued=0, reserved=0, spent=0, remaining=0, non_model_limit=0, model_limit=0, C=False,
              limits_if_C=dict(slots=90, requests=6300, per_trial=70, seconds=1800, input=1048576, output=8192,
                   unit='1e-8 CNY', peak_miss=200, peak_output=800, per_call=judge.RESERVE,
                   D=4200*judge.RESERVE,V=2100*judge.RESERVE,total=judge.CAP),
              stop=['unconfirmed free use','unknown effect','unknown cleanup','changed identity',
                    'unconfirmed approval','limit exceeded','exposure','any meter conflict'])


def order():
    return [task+'-'+arm for task in judge.LEVELS for arm in judge.order_for(task,'WINNER')]


def positions():
    return [dict(index=i, slot=slot, batch='R57', status='WAITING', source='unstarted', attempts=[],
                 releases=[], receipts=[], charged=0, pending=0, verdict=None, trigger=None)
            for i,slot in enumerate(order(),1)]


def manifest(start):
    public = []
    for c in isolate.cases():
        case = {k:c[k] for k in ('id','level','repo','sha256','url','task','required','targets')}
        case.update(commitment=isolate.token(c),goal_sha256=isolate.sha(c['goal'].encode()),
                    scope=c['targets']+([c['added'][0]] if 'added' in c else []))
        public.append(case)
    return dict(baseline=BASE, peer=start['peer'], authorization=LIMITS, variants=FACTS,
                order=order(), D=public, V=dict(status='WAITING', access=False, commitments=None,
                        controls=None, anonymous_repositories=None, level_counts=[3]*5, slots=30,
                        exclusion='old V closed. Independent collision and custody proof missing'),
                gates=dict(real=False, historical_pending=6, independent_custody=False, opened=False,
                           decision='keep M', model_version=None, live_billing=None),
                common=dict(entry='decision_peer run', provider='deepseek', model='Flash (conditional)',
                     effort='high', memory='decision', projection='after two batches, 8192 detail bytes',
                     steps=631, calls=70, output=8192, command_ms=10000,
                     tools=['read_file','write_file','apply_edits','bash','read_job','read_evidence after projection'],
                     grants=['read','write','execute','log'], search=False, approval='positive per action only',
                     delivery='worktree', image=isolate.IMAGE, policy=isolate.POLICY,
                     live_program_inventory=None, live_grant=None),
                thresholds=dict(D='60 valid. counted wins >=1, zero losses, no new regression or incident',
                        rank=['-counted','estimated group cost','requests','arm'],
                        V='30 valid. counted wins >=2 across repos including L3+, no loss or new regression',
                        adoption='exact product assembly and final regression required'))


def inspect_manifest(obj,start):
    if obj!=manifest(start) or start['base']!=BASE or start['scope']!='A+B':
        raise ValueError('authorization, baseline, matrix or cost changed')


def inspect_positions(rows):
    expected=positions()
    seen=set()
    for row in rows:
        index=row['index']
        if type(index)!=int or not 1<=index<=len(expected) or index in seen or row!=expected[index-1]:
            raise ValueError('unregistered position, dispatch, outcome, receipt or budget')
        seen.add(index)
    if [r['index'] for r in rows]!=sorted(seen):
        raise ValueError('wrong order')
    return len(expected)-len(rows)


if __name__=='__main__':
    out=ROOT/'docs/acceptance/r51-r57'
    start=json.loads((out/'evidence/start.json').read_bytes())
    with (out/'manifest.json').open('x') as f:
        json.dump(manifest(start), f, indent=2, sort_keys=True)
        f.write('\n')
    with (out/'results.jsonl').open('x') as f:
        for row in positions():
            f.write(json.dumps(row,sort_keys=True)+'\n')
