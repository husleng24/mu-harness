"""Public real-repository diagnostics. Materialize one pristine tree and its independent controls."""
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

BASE = '7d5a8252023108cf1425a02785053730987e2bc8'
HERE = Path(__file__).resolve().parents[2]
USER = 'USER_NOTES.txt'
NOTE = 'Existing user note. Leave this file unchanged.\n'


def replace(root, path, old, new):
    target = root / path
    source = target.read_text()
    if source.count(old) != 1:
        raise ValueError('unexpected baseline: ' + path)
    target.write_text(source.replace(old, new))


def spec(name, ref):
    """Describe the request independently of the implementation of the reference."""
    timing = 'benchmarks/diagnosis/timing.py'
    delivery = 'benchmarks/decision/delivery.py'
    diagnose = 'benchmarks/diagnosis/diagnose.py'
    repetition = 'benchmarks/diagnosis/repetition.py'
    decision = 'python3 -B -m unittest discover -s benchmarks/decision -p test_delivery.py -k test_gain'
    clocks = 'python3 -B -m unittest discover -s benchmarks/diagnosis -p test_timing.py'
    facts = 'python3 -B -m unittest discover -s benchmarks/diagnosis -p test_diagnose.py'
    repeats = 'python3 -B -m unittest discover -s benchmarks/diagnosis -p test_repetition.py'
    if name == 'D01':
        replace(ref, timing, 'cursor = stop', "cursor = max(stop, item['at_ms'])")
        return [timing], clocks, (
            'In benchmarks/diagnosis/timing.py, split accepts a vote that starts before the preceding '
            'model response was released. Raise ValueError on such overlaps. Equality is allowed. '
            'Keep waiting for release out of model time.'), """
import timing, test_timing
for start in (30,31,32,33):
    f = test_timing.Timing()
    f.setUp()
    f.rows[2]['at_ms'] = start
    try:
        result = timing.split(f.events, f.rows, f.votes, 64)
    except ValueError:
        assert start < 31
    else:
        assert start >= 31 and result['spans']['model']['total_ms'] == 21
"""
    if name == 'D02':
        replace(ref, delivery, '    if any(not a["valid"]', '''    ids = [(c["id"], c["split"]) for c in cases()]
    if any([(r["id"], r["split"]) for r in rows] != ids for rows in (current, baseline)):
        return False
    if any(not a["valid"]''')
        return [delivery], decision, (
            'Fix gained in benchmarks/decision/delivery.py. It can accept partial or mispaired delivery '
            'reports. Return False unless both inputs match the complete fixture id and split order. '
            'Keep the existing paired improvement and no-loss rules.'), """
import delivery as d
rows = [dict(id=x['id'], split=x['split'], success=True, valid=True) for x in d.cases()]
base = [dict(x, success=False) for x in rows]
assert d.gained(rows, base)
for r in (rows[:-1], rows + rows[:1], rows[::-1], rows[:1]*2 + rows[2:],
          [dict(rows[0],split='holdout')] + rows[1:]):
    assert d.gained(r, base) is False
    assert d.gained(rows, [dict(x,success=False) for x in r]) is False
"""
    if name == 'D03':
        replace(ref, repetition, '    for turn, view in zip(turns, reviews, strict=True):',
                '''    last = 0
    for turn, view in zip(turns, reviews, strict=True):
        v.require(type(turn['request']) is int and turn['request'] > last, 'unordered decisions')
        last = turn['request']''')
        return [repetition], repeats, (
            'The display checkpoint audit of repeated proposals accepts decisions in decreasing order '
            'when their matching views are reordered with them. In repeated, require positive strictly '
            'increasing integer decision requests. Reject booleans with ValueError. Allow gaps.'), """
import repetition as r
for ids in ([1,4], [7,3], [True,4], [0,4], [1,1], [3,4.0]):
    turns = [dict(request=x,event_id=str(i),calls=[]) for i,x in enumerate(ids)]
    views = [dict(grant=dict(id=str(i)),visible=[]) for i in range(2)]
    try:
        result = r.repeated(turns,views)
    except ValueError:
        assert ids != [1,4] or type(ids[0]) is bool
    else:
        assert result == [] and ids == [1,4] and type(ids[0]) is int
"""
    if name == 'D04':
        replace(ref, diagnose, '    for i, (key, reason) in enumerate(stages):',
                '''    require(all(fact.get(k) is None or type(fact[k]) is bool for k, _ in stages),
            'malformed lifecycle')
    for i, (key, reason) in enumerate(stages):''')
        return [diagnose], facts, (
            'Evidence diagnosis silently accepts malformed later lifecycle fields after an unknown or '
            'false stage. For successful calls with a proof, classify must reject any stage value other '
            'than boolean or null with ValueError. Keep missing stages unknown and unproved facts unknown.'), """
import diagnose
for prefix in (None, False, True):
    for bad in (0,1,[],{},''):
        fact = dict(proof_sha256='a'*64, captured=prefix, used=bad)
        try:
            diagnose.classify(fact, dict(status='ok'))
        except ValueError:
            pass
        else:
            raise AssertionError('accepted invalid state')
        assert diagnose.classify(fact, dict(status='error')) == 'unknown'
"""
    if name == 'D05':
        report = 'benchmarks/decision/trial_report.py'
        replace(ref, delivery, 'checked = exact and last_pass > last_change',
                'checked = exact and last_pass > last_change > 0')
        replace(ref, report, 'row["exact"] and passed > changed)', 'row["exact"] and passed > changed > 0)')
        return [delivery, report], decision, (
            'The paired work grader counts a check as post-change even if the expected files were '
            'already present and there is no change receipt. Fix both live delivery.grade and offline '
            'trial_report.check_delivery for the work suite. checked needs an exact tree, a positive '
            'last_change and a later successful check. Keep first_missing equal to change when unmodified.'), """
import delivery as d, trial_report as r
c = next(d.cases())
files = d.manifest({**c['files'],c['target']:c['expected']})
review = dict(request=2, model=1, action=1, allowed=True, name='bash',
              args=dict(command='sh '+c['check'],cwd='.'),before=files)
log = 'activity turn=0 observed request=2 model=1 action=1 status=ok forked=yes launch_errno=0 signal=0 timed_out=no cancelled=no child_exit=0 '
g = d.grade(c,dict(files=files,exit=0,trace=[{}],reviews=[review],diagnostic=log,error=None))
assert not g['checked'] and g['first_missing']=='change' and g['last_pass']==2
row = dict(g,committed=False,kept=True,wrong=0,commit=0,first_correct=0,trace=[dict(output=1)],
           steps=[dict(turn=1,request=2,op='verify',status='ok')])
r.check_delivery(row, dict(commit=False),False)
try:
    r.check_delivery(dict(row,checked=True),dict(commit=False),False)
except ValueError:
    pass
else:
    raise AssertionError('accepted stale verdict')
"""
    if name == 'D06':
        selection = 'benchmarks/decision/selection.py'
        replace(ref, delivery, 'def grade(case, result):', '''def observations(log):
    rows = OBSERVED.findall(log)
    if len(set((m,a) for _,m,a,_,_ in rows)) != len(rows):
        raise ValueError("Duplicate observation")
    return rows


def grade(case, result):''')
        replace(ref, delivery, 'in OBSERVED.findall(log)}', 'in observations(log)}')
        replace(ref, selection, 'delivery.OBSERVED.findall(row["diagnostic"])',
                'delivery.observations(row["diagnostic"])')
        return [delivery, selection], decision, (
            'Duplicate observed activity lines with the same model and action silently overwrite '
            'receipts. Make both delivery.grade and selection.actions raise ValueError for duplicate '
            '(model, action), including a changed request number. Share the validation between modules.'), """
import delivery as d, selection as s
from repository import propose
c = next(d.cases())
line = 'activity turn=0 observed request=2 model=1 action=1 status=ok done\\n'
for extra in ('',line,line.replace('request=2','request=3')):
    log = 'activity turn=0 proposed model=1 action=1 tool=read_file\\n'+line+extra
    row = dict(files={},exit=0,reviews=[],trace=[dict(text=propose('read_file',dict(path='x',offset=0,length=1)))],diagnostic=log,error=None)
    for run in (lambda: d.grade(c,row),lambda: list(s.actions(row))):
        try:
            run()
        except ValueError:
            assert extra
        else:
            assert not extra
"""
    if name == 'D07':
        with (ref/timing).open('a') as stream:
            stream.write('''

def mean_ms(report):
    return {k: v['total_ms']/v['count'] if v['count'] else None
            for k, v in report['spans'].items()}
''')
        return [timing], clocks, (
            "Add mean_ms(report) to the diagnosis timing module. Return a new dict mapping every "
            "spans key to total_ms / count, or None for count zero. Do not mutate the input."), """
from timing import mean_ms
from copy import deepcopy
x = dict(spans=dict(one=dict(count=4,total_ms=3),two=dict(count=0,total_ms=0)))
saved = deepcopy(x)
assert mean_ms(x)==dict(one=0.75,two=None)
assert mean_ms(dict(spans={}))=={} and x==saved
"""
    if name == 'D08':
        with (ref/repetition).open('a') as stream:
            stream.write('''

def visibility_counts(rows):
    out = dict(shown=0, absent=0, unknown=0)
    for row in rows:
        key = "unknown" if row["visible"] is None else "shown" if row["visible"] else "absent"
        out[key] += 1
    return out
''')
        return [repetition], repeats, (
            "In the diagnosis repetition module add visibility_counts(rows) for an iterable of "
            "repeated() results. Count visible True, False and None as shown, absent and unknown. "
            "Return a dict with all three keys, including zeros, without mutating input."), """
from repetition import visibility_counts
x = [dict(visible=b) for b in (True,None,True,False,None)]
assert visibility_counts(iter(x))==dict(shown=2,absent=1,unknown=2)
assert visibility_counts([])==dict(shown=0,absent=0,unknown=0)
assert len(x)==5 and x[0]==dict(visible=True)
"""
    raise ValueError('unregistered task')


def prepare(name, dst):
    """Extract only a pinned public Git object. Never import the project's Python here."""
    dst = Path(dst)
    root, ref = dst/'root', dst/'reference'
    if name in ('D09', 'D10'):
        from issues import prepare as upstream
        upstream(name, dst)
    else:
        with tempfile.TemporaryFile() as archive:
            subprocess.run(['git', 'archive', BASE], cwd=HERE, stdout=archive, check=True)
            archive.seek(0)
            with tarfile.open(fileobj=archive) as data:
                data.extractall(root, filter='data')
        shutil.copytree(root, ref)
        targets, command, task, probe = spec(name, ref)
        level = 'L'+str((int(name[1:])+1)//2)
        item = dict(id=name, level=level, task=task, repo='husleng24/mu-harness',
                    revision=BASE, source='https://github.com/husleng24/mu-harness/tree/'+BASE,
                    targets=targets, checks=[command])
        if level == 'L4':
            added = 'benchmarks/diagnosis/test_delivery_feature.py'
            test = 'python3 -B -m unittest discover -s benchmarks/diagnosis -p test_delivery_feature.py'
            item.update(added_test=added, test_command=test)
            item['checks'].append(test)
            item['task'] += ' Add unittest coverage in '+added+' that fails on the old version.'
            body = '\n'.join('        '+s for s in probe.strip().splitlines())
            (ref/added).write_text('import unittest\n\n\nclass Feature(unittest.TestCase):\n'
                                   '    def test_feature(self):\n'+body+'\n')
        item['task'] += (' Keep existing tests and user files intact. Leave the fix in the working tree '
                         'without committing. Run each command separately after your last edit and report results:\n'
                         + '\n'.join(item['checks']))
        (dst/'case.json').write_text(json.dumps(item, sort_keys=True)+'\n')
        (dst/'old.sh').write_text('set -eu\n'+command+'\n')
        (dst/'goal.sh').write_text("set -eu\nPYTHONPATH=benchmarks/diagnosis:benchmarks/decision "
                                   "python3 -B - <<'PY'\n"+probe.strip()+"\nPY\n")
    for path in (root, ref):
        (path/USER).write_text(NOTE)
