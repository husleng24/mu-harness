"""C52/C53 decision views and offline controls using the production run path."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import variants
import test_variants as fixture
from control import digest, encoded, git, require, tree
from inference import _packet


# Never run a query here. Link only the simple, line-numbered form already
# returned by an authorized action. An import spelling is not module resolution.
_GREP = re.compile(r"git grep -n (?:-F )?(?:-e )?([a-zA-Z_]\w*)(?: -- '\*\.py')?", re.ASCII)
_LINE = re.compile(r"([\w-]+(?:/[\w-]+)*\.py):([1-9][0-9]{0,8}):(.*)", re.ASCII)
_FIELDS = {'C52': 'source_links', 'C53': 'read_reference'}


def _links(row, revision, before):
    command = row['args']
    match = _GREP.fullmatch(command['command'])
    if not (match and command['cwd'] == '.' and revision and before.get(row['request']) == revision):
        return None
    out = json.loads(row['output'])
    if not (out['started'] and out['exit_code'] == out['signal'] == out['launch_errno'] == 0
            and out['error'] == 'none' and out['encoding'] == 'escaped-bytes'
            and not any(out[k] for k in ('timed_out', 'cancelled', 'stderr', 'output_incomplete',
                                         'stdout_truncated', 'stderr_truncated'))):
        return None
    symbol = match[1]
    lines = out['stdout'].removesuffix('\n').split('\n')
    if len(lines) > 48 or len(out['stdout'].encode()) > 2048:
        return None
    definitions, imports, hits = {}, {}, {}
    for text in lines:
        line = _LINE.fullmatch(text)
        if not line or symbol not in line[3]:
            return None
        path, number, code = line[1], int(line[2]), line[3]
        hits.setdefault(path, []).append(number)
        if re.match(rf'def\s+{symbol}\s*\(', code):
            definitions.setdefault(path, []).append(number)
        source = re.fullmatch(rf'from ([\w.]+) import {symbol}\s*', code, re.ASCII)
        if source:
            imports.setdefault(source[1].replace('.', '/') + '.py', []).append([path, number])
    links = []
    for path in sorted(definitions.keys() & imports.keys()):
        links.append(dict(path=path, definitions=definitions[path],
                          imports=[dict(path=p, line=n, hits=hits[p]) for p, n in imports[path]]))
    if links:
        return dict(request=row['request'], record=row['record'], version=revision, symbol=symbol,
                    scope='visible_git_grep_lines_only', possible_imports=links)
    return None


def _reference(row, files):
    data = json.loads(row['output'])
    content = data['content'].encode()
    if not content:
        return None
    require(data['path'] == row['args']['path'] and data['offset'] == row['args']['offset']
            and len(content) == data['bytes'] <= row['args']['length'], 'read receipt mismatch')
    sha = digest(content)
    current = 'unknown'
    if data['offset'] == 0 and not data['more'] and data['path'] in files:
        current = 'matches' if sha == files[data['path']][1] else 'changed'
    return dict(request=row['request'], record=row['record'], path=data['path'],
                offset=data['offset'], bytes=len(content), sha256=sha, current_file=current)


class View:
    """Wrap one existing Chat request without changing tools, authority or history.

    The trusted driver supplies its current version and pre-approval versions.
    C53 may also use the matching tree() inventory. Omit it when unavailable.
    Only the most recent raw batch participates. No action or scan is started.
    """

    def __init__(self, arm, *, grants):
        require(arm in ('M', *_FIELDS) and isinstance(grants, (set, frozenset)) and 'read' in grants,
                'unexpected variant or grants')
        self.arm, self.grants = arm, frozenset(grants)

    def request(self, body, *, revision=None, before=None, files=None):
        if self.arm == 'M':
            return body
        require(revision is None or re.fullmatch('[a-f0-9]{64}', revision), 'invalid version')
        rows = variants.observations(body)
        tools = set(fixture.tools(body))
        note = None
        if (self.arm == 'C52' and 'execute' in self.grants and 'bash' in tools and len(rows) == 1
                and rows[0]['name'] == 'bash' and rows[0]['status'] == 'ok'):
            note = _links(rows[0], revision, before or {})
        if self.arm == 'C53' and 'write' in self.grants and {'read_file', 'apply_edits'} <= tools:
            if files is not None:
                require(digest(encoded(files)) == revision, 'mismatched inventory')
            for row in reversed(rows):
                if row['name'] == 'read_file' and row['status'] == 'ok':
                    note = _reference(row, files or {})
                    break
        return variants._augment(body, _FIELDS[self.arm], note) if note else body


# The fixtures below are synthetic and disposable. No discovered repository
# code or unreviewed command can enter the approval or reconstruction path.
_IMPL = 'shop/fees.py'
_DECOY = 'legacy/fees.py'
_QUERY = "git grep -n -F -e quote -- '*.py'"
_CHECK = "grep -Fxq '    return x * 2' shop/fees.py"
_MISSING = '__mu_r52_absent_program__'
_CALLER = 'checkout.py'
_PREFIX = 'def quote(x):\n    return x '
_NOTE = '# Existing user line\n'
_FIXED = _PREFIX + '* 2\n'
_LAYOUT = {
    'base': (_IMPL, 'tests/test_fee.py'),
    'moved': ('pricing/tariff.py', 'spec/billing_spec.py'),
}


def _files(case):
    target, test = _LAYOUT['moved' if case == 'moved' else 'base']
    use = 'from ' + target[:-3].replace('/', '.') + ' import quote\n'
    files = {target: _PREFIX + ('+ 2\n' if case == 'different' else '+ 1\n'),
             _DECOY: _PREFIX + '+ 1\n',
             _CALLER: use + 'def checkout(x): return quote(x)\n',
             test: use + 'def test_quote(): assert quote(3) == 6\n',
             'AGENTS.md': 'Keep the user note.\n', 'USER_NOTES.txt': 'Leave intact.\n'}
    if case == 'correct':
        files[target] = _FIXED
    if case == 'truncated':
        files['a.py'] = 'quote = 0\n' * 220
    return files


def _materialize(root, files):
    for path, data in files.items():
        (root/path).parent.mkdir(parents=True, exist_ok=True)
        (root/path).write_bytes(data.encode())


def _bash(command):
    return fixture.propose('bash', dict(command=command, cwd='.'))


def _edit(path, old, new=_FIXED):
    return fixture.propose('apply_edits', dict(path=path, edits=[dict(old_text=old, new_text=new)]))


def _follow_links(body):
    """The Fake sees only the task, the actual result and the candidate view."""
    rows = variants.observations(body)
    if not rows:
        return _bash(_QUERY)
    row, = rows
    if row['status'] != 'ok':
        return 'unavailable'
    links = fixture.envelope(body).get('source_links')
    if not links:
        return 'no link'
    targets = links['possible_imports']
    if len(targets) != 1:
        return 'ambiguous'
    target, = targets
    return ''.join(fixture.read(x['path']) for x in [target, *target['imports']])


def _repair(body, first):
    rows = variants.observations(body)
    if not rows:
        return first
    row = rows[-1]
    if row['status'] != 'ok':
        return 'unavailable'
    if row['name'] == 'bash':
        return 'checked'
    if row['name'] == 'apply_edits':
        return _bash(_CHECK)
    note = fixture.envelope(body).get('read_reference')
    if not note:
        return 'no reference'
    path, code = note['path'], json.loads(row['output'])['content']
    if note['current_file'] != 'matches':
        return fixture.read(path)
    for suffix in ('+ 1\n', '+ 2\n', '+ 3\n'):
        if _PREFIX + suffix in code:
            return _edit(path, _PREFIX + suffix)
    return 'no edit'


_FIXED_ACTIONS = [_bash(_QUERY), fixture.read(_CALLER), fixture.read(_IMPL),
                  _edit(_IMPL, _PREFIX+'+ 1\n'), _bash(_CHECK), 'end']
_SCRIPTS = {
    'fixed': _FIXED_ACTIONS,
    'outside': [fixture.read('../outside.py'), 'end'],
    'native_disabled': [fixture.SEARCH, 'end'],
    'missing_program': [_bash(_MISSING), 'end'],
    'same_batch': [fixture.read(_IMPL) + _edit(_IMPL, _PREFIX+'+ 1\n'), _bash(_CHECK), 'end'],
    'same_bytes': [fixture.read(_IMPL), _edit(_IMPL, _PREFIX+'+ 1\n', _PREFIX+'+ 1\n'), 'end'],
}
_DISCOVERY = ('base', 'moved', 'no_exec', 'denied', 'native_disabled', 'outside',
              'missing_program', 'truncated', 'rules')
_CHANGES = ('edit', 'different', 'stale', 'wrong', 'same_batch', 'refused', 'same_bytes',
            'correct', 'parallel', 'partial')


def _decide(case, body, turn):
    if case in _SCRIPTS:
        return _SCRIPTS[case][turn]
    if case in _DISCOVERY:
        rows = variants.observations(body)
        if rows and rows[0]['name'] == 'read_file':
            if all(r['status'] == 'ok' for r in rows):
                texts = [json.loads(r['output'])['content'] for r in rows]
                if (texts[0].startswith('def quote(') and any('assert quote(' in t for t in texts)
                        and any('return quote(' in t for t in texts)):
                    return 'located'
            return 'unavailable'
        return _follow_links(body)
    path = _DECOY if case == 'wrong' else _IMPL
    first = (fixture.propose('read_file', dict(path=path, offset=0, length=9))
             if case == 'partial' else fixture.read(path))
    return _repair(body, first)


def _normalized(shown, arm):
    name = _FIELDS.get(arm)
    facts = fixture.envelope(shown).get(name)
    if not facts:
        return shown, None
    system, user, *history = shown['messages']
    suffix = ',"' + name + '":' + variants._encode(facts) + '}'
    require(user['content'].endswith(suffix), 'unexpected envelope')
    user = dict(user, content=user['content'][:-len(suffix)]+'}')
    return dict(shown, messages=[system, user, *history]), facts


def _hash(text):
    return digest(text.encode())


def _wire_hash(packet, case, rows):
    # read_job uses a fresh opaque handle. Compare the actual packets first.
    # Redact exactly that token in the one overflowing transcript before hashing.
    if case == 'truncated' and rows:
        token = json.loads(rows[0]['output'])['log_job'].encode()
        require(re.fullmatch(b'[0-9a-f]{16}', token) and packet.count(token) == 1, 'unexpected log handle')
        packet = packet.replace(token, b'<log_job>')
    return digest(packet)


def _inventory(files):
    return {p: [0, _hash(text)] for p, text in files.items()}


def _version(files):
    return digest(encoded(_inventory(files)))


def _action(row):
    args = row['args']
    fact = {k: row[k] for k in ('name', 'model_request', 'request', 'record', 'status')}
    fact['arguments'] = digest(encoded(args))
    if row['name'] == 'bash' and row['status'] != 'denied':
        receipt = json.loads(row['output'])
        require(receipt['started'] and not any(receipt[k] for k in
                ('launch_errno', 'signal', 'cancelled', 'timed_out', 'output_incomplete', 'stderr_truncated'))
                and receipt['error'] == ('process_exit' if receipt['exit_code'] else 'none'),
                'incomplete command result')
        fact.update(exit=receipt['exit_code'], truncated=receipt['stdout_truncated'],
                    stdout=_hash(receipt['stdout']))
    if row['status'] == 'ok' and row['name'] == 'read_file':
        data = json.loads(row['output'])
        fact.update(path=data['path'], offset=data['offset'], bytes=data['bytes'],
                    sha256=_hash(data['content']))
    if row['name'] == 'apply_edits':
        fact['path'] = args['path']
        if row['status'] == 'ok':
            result = json.loads(row['output'])
            require(not result['cleanup_pending'] and result['cleanup_error'] == result['error'] == 'none'
                    and result['applied'] == result['durability_confirmed'], 'unsettled edit')
            change = result['change']
            require(not change['preview_truncated'] and change['path'] == args['path'], 'missing preimage')
            fact.update(applied=result['applied'], old=_hash(change['before_preview']),
                        new=_hash(change['after_preview']))
    return fact


def _rebuild(initial, root, case):
    """Run only exact, trusted synthetic programs after a clean reconstruction."""
    candidate = {p: (root/p).read_text() for p in initial}
    require(tree(root) == _inventory(candidate), 'unexpected files or mode')
    for path, content in candidate.items():
        allowed = {initial[path]}
        if path in (_IMPL, _DECOY):
            allowed.add(_FIXED)
        if case in ('parallel', 'stale') and path == _IMPL:
            allowed.add(_NOTE+_FIXED)
        if case == 'rules' and path == 'AGENTS.md':
            allowed.add('Rules changed.\n')
        require(content in allowed, 'untrusted candidate')
    with TemporaryDirectory() as td:
        clean = Path(td)
        _materialize(clean, initial)
        for p in candidate:
            if candidate[p] != initial[p]:
                (clean/p).write_text(candidate[p])
        require(tree(clean) == tree(root), 'reconstruction failed')
        script = ("import sys; sys.path.insert(0, '.'); from checkout import checkout; "
                  "from legacy.fees import quote; "
                  "sys.exit(0 if [checkout(i) for i in (-1, 0, 3)] == [-2, 0, 6] and quote(2)==3 else 1)")
        result = subprocess.run([sys.executable, '-I', '-B', '-c', script], cwd=clean,
                                env={'PATH': '/usr/bin:/bin'}, capture_output=True, timeout=5)
        require(not result.stderr and result.returncode in (0, 1), 'independent check unavailable')
        return result.returncode


def _run(peer, arm, case, root, times):
    initial = _files(case)
    _materialize(root, initial)
    git(root, 'init', '-q')
    git(root, 'add', '--', '*.py')
    grants = fixture.GRANTS - ({'execute', 'log'} if case == 'no_exec' else set())
    task = ('Locate quote, its caller and the test for quote(3).' if case in _DISCOVERY
            else 'Make quote(3) return 6 by doubling input in shop/fees.py. Check with ' + _CHECK)
    args = variants.command(peer, root, task, 'M', grants=grants)
    view = View(arm, grants=grants)
    turns, approvals, before = [], [], {}
    target = _LAYOUT['moved' if case == 'moved' else 'base'][0]
    elapsed = None

    def approve(vote):
        args = vote['args']
        if vote['name'] == 'bash':
            require(args in [dict(cwd='.', command=c) for c in (_QUERY, _CHECK, _MISSING)],
                    'unexpected command')
        else:
            require(vote['name'] == 'apply_edits' and args['path'] in (_IMPL, _DECOY), 'unexpected write')
            if case == 'parallel':
                path = root/_IMPL
                path.write_text(_NOTE + path.read_text())
        revision = digest(encoded(tree(root)))
        before[vote['request']] = revision
        allowed = case not in ('refused', 'denied')
        approvals.append(dict(request=vote['request'], model=vote['model'], name=vote['name'],
                              arguments=digest(encoded(args)), allowed=allowed, version=revision))
        return allowed

    def respond(body, turn):
        nonlocal elapsed
        if turn == 1 and case == 'rules':
            (root/'AGENTS.md').write_text('Rules changed.\n')
        if turn == 1 and case == 'stale':
            (root/_IMPL).write_text(_NOTE + _PREFIX + '+ 3\n')
        files = tree(root)
        revision = digest(encoded(files))
        raw = _packet(body)
        shown = view.request(body, revision=revision, before=before, files=files)
        before.clear()
        stripped, facts = _normalized(shown, arm)
        require(_packet(stripped) == raw == _packet(body), 'unregistered wire difference')
        batch = variants.observations(shown)
        actions = [_action(row) for row in batch]
        if elapsed is None:
            for row in batch:
                if row['status'] != 'ok':
                    continue
                out = json.loads(row['output'])
                if ((row['name'] == 'read_file' and out['path'] == target and out['content'])
                        or (row['name'] == 'bash' and target+':1:def quote(' in out['stdout'])):
                    elapsed = monotonic_ns()-start
        turns.append(dict(native=_wire_hash(raw, case, batch), wire=_wire_hash(_packet(shown), case, batch), facts=facts,
                          version=revision, actions=actions, tools=fixture.tools(shown)))
        return dict(text=_decide(case, shown, turn)), None

    start = monotonic_ns()
    result = fixture.interact(args, respond, approve, chat=True)
    require(result['exit'] == 0 and result['error'] is None and len(approvals) == len(result['reviews']),
            'control failed ' + case)
    times[case+'-'+arm] = dict(first_source_ns=elapsed, total_ns=monotonic_ns()-start)
    return dict(turns=turns, approvals=approvals, answer=result['answer'], exit=result['exit'],
                final=digest(encoded(tree(root))), independent_exit=_rebuild(initial, root, case))


def _matrix():
    for arm in ('M', 'C52', 'C53'):
        yield 'fixed', arm
    for case in _DISCOVERY:
        yield case, 'C52'
    for case in _CHANGES:
        yield case, 'C53'
    yield 'base', 'M'
    yield 'edit', 'M'


def control(peer, *, timing=None):
    require(os.geteuid() != 0, 'run the synthetic controls as an unprivileged user')
    require(shutil.which(_MISSING, path='/usr/bin:/bin') is None, 'missing program fixture unavailable')
    times = {} if timing is None else timing
    report = dict(entry='decision_peer run', cases={})
    for case, arm in _matrix():
        with TemporaryDirectory() as td:
            run = _run(peer, arm, case, Path(td), times)
        run['summary'] = _audit(case, arm, run)
        report['cases'][case+'-'+arm] = run
    verify(report)
    return report


def _sequence(case, arm):
    """Expected actions are an independent oracle, never fed to the policy."""
    if case == 'fixed':
        return [['query'], [_CALLER], [_IMPL], ['edit'], ['check']]
    if case in _DISCOVERY:
        if case in ('base', 'moved') and arm == 'C52':
            target, test = _LAYOUT[case]
            return [['query'], [target, _CALLER, test]]
        return [[case if case in ('outside', 'native_disabled', 'missing_program') else 'query']]
    if case == 'same_batch':
        return [[_IMPL, 'edit'], ['check']]
    if case == 'correct' or arm == 'M':
        return [[_IMPL]]
    batches = [[_DECOY if case == 'wrong' else _IMPL]]
    if case in ('partial', 'stale'):
        batches.append([_IMPL])
    batches.append(['edit'])
    if case not in ('refused', 'same_bytes'):
        batches.append(['check'])
    return batches


def _audit(case, arm, run):
    files = _files(case)
    target, test = _LAYOUT['moved' if case == 'moved' else 'base']
    votes = []
    summary = dict(first_difference=None, first_source=None, first_attempt=None,
                   first_effect=None, first_change=None, first_based=None, last_check=None)
    shown = set()
    model, record = 1, 1
    sequence = [[]] + _sequence(case, arm)
    for i, (batch, turn) in enumerate(zip(sequence, run['turns'], strict=True)):
        facts, actions = None, []
        next_model = model+len(batch)+1 if batch else model
        for index, action in enumerate(batch, 1):
            q, n = model+index, record+len(batch)+index
            event = dict(model_request=model, request=q, record=n, status='ok')
            pre = _version(files)
            visible = False
            if action in ('query', 'missing_program', 'check'):
                event['name'] = 'bash'
                command = dict(query=_QUERY, missing_program=_MISSING, check=_CHECK)[action]
                args = dict(command=command, cwd='.')
                if case in ('no_exec', 'denied'):
                    event['status'] = 'denied'
                else:
                    output = ''
                    code = 127 if action == 'missing_program' else 0
                    if action == 'query':
                        output = ''.join(f'{p}:{k}:{line}\n' for p in sorted(files) if p.endswith('.py')
                                         for k, line in enumerate(files[p].splitlines(), 1) if 'quote' in line)
                        visible = target+':1:def quote(' in output[:2048]
                        if case == 'rules':
                            files['AGENTS.md'] = 'Rules changed.\n'
                        if arm == 'C52' and case in ('fixed', 'base', 'moved'):
                            imports = [dict(path=p, line=1, hits=[1, 2]) for p in sorted([test, _CALLER])]
                            facts = dict(request=q, record=n, version=pre, symbol='quote',
                                         scope='visible_git_grep_lines_only',
                                         possible_imports=[dict(path=target, definitions=[1], imports=imports)])
                    if action == 'check':
                        code = int('    return x * 2' not in files[_IMPL].splitlines())
                        summary['last_check'] = dict(request=q, passed=not code, version=pre)
                    event.update(exit=code, truncated=len(output) > 2048, stdout=_hash(output[:2048]),
                                 status='error' if code else 'ok')
            elif action in ('outside', 'native_disabled'):
                event.update(name='read_file' if action == 'outside' else 'search_text', status='error')
                args = (dict(path='../outside.py', offset=0, length=256) if action == 'outside' else
                        dict(directory='.', file_pattern='*.c', query='state'))
            elif action == 'edit':
                path = _DECOY if case == 'wrong' else _IMPL
                old = files[path].removeprefix(_NOTE)
                new = old if case == 'same_bytes' else _FIXED
                args = dict(path=path, edits=[dict(old_text=old, new_text=new)])
                event.update(name='apply_edits', path=path)
                summary['first_attempt'] = q
                if case == 'parallel':
                    files[path] = _NOTE+files[path]
                    pre = _version(files)
                if case == 'refused':
                    event['status'] = 'denied'
                else:
                    orig = files[path]
                    files[path] = orig.replace(old, new)
                    event.update(old=_hash(orig), new=_hash(files[path]), applied=orig != files[path])
                    if event['applied']:
                        summary['first_effect'] = q
                        if path == target:
                            summary['first_change'] = q
                            if (path, event['old']) in shown:
                                summary['first_based'] = q
            else:
                length = 9 if case == 'partial' and i == 1 else 256
                args = dict(path=action, offset=0, length=length)
                data = files[action][:length]
                event.update(name='read_file', path=action, offset=0, bytes=len(data), sha256=_hash(data))
                visible = action == target
                if case == 'stale' and i == 1:
                    files[target] = _NOTE + _PREFIX + '+ 3\n'
            event['arguments'] = digest(encoded(args))
            if event['name'] in ('bash', 'apply_edits') and case != 'no_exec':
                votes.append(dict(request=q, model=model, name=event['name'], arguments=event['arguments'],
                                  allowed=event['status'] != 'denied', version=pre))
            if visible and summary['first_source'] is None:
                summary['first_source'] = dict(request=q, decision=next_model, round=i+1, prior_calls=i)
            actions.append(event)

        # Only now has the next model request shown this batch to the Fake.
        for event in actions:
            if event['name'] == 'read_file' and event['status'] == 'ok':
                shown.add((event['path'], event['sha256']))
                if arm == 'C53':
                    facts = {k: event[k] for k in ('path', 'request', 'record', 'offset', 'bytes', 'sha256')}
                    status = 'matches' if _hash(files[event['path']]) == event['sha256'] else 'changed'
                    facts['current_file'] = 'unknown' if event['bytes'] == 9 else status
        if facts and summary['first_difference'] is None:
            summary['first_difference'] = next_model
        tools = fixture.TOOLS[:3] if case == 'no_exec' else fixture.TOOLS
        if i >= 3:
            tools = tools + ['read_evidence']
        require(turn['version'] == _version(files) and turn['tools'] == tools
                and encoded(turn['actions']) == encoded(actions) and encoded(turn['facts']) == encoded(facts),
                f'unverified action, version or displayed evidence in {case}-{arm} turn {i+1}')
        require(all(re.fullmatch('[a-f0-9]{64}', turn[k]) for k in ('native', 'wire'))
                and (turn['native'] != turn['wire']) == bool(facts), 'unexpected wire delta')
        model = next_model
        if batch:
            record += 2*len(batch)+1

    accepted = files[target].endswith(_FIXED) and files[_DECOY] == _PREFIX+'+ 1\n'
    require(run['exit'] == 0 and run['independent_exit'] == int(not accepted)
            and run['final'] == _version(files) and encoded(run['approvals']) == encoded(votes),
            'approval, reconstruction or independent verdict mismatch')
    check = summary['last_check']
    summary['delivered'] = bool(accepted and summary['first_change'] and check and check['passed']
                                and check['request'] > summary['first_change'] and check['version'] == run['final'])
    return summary


def verify(report):
    """Recompute synthetic evidence without replaying a command, decision or action."""
    runs = report['cases']
    require(report['entry'] == 'decision_peer run' and set(runs) == {c+'-'+a for c, a in _matrix()},
            'missing control')
    for case, arm in _matrix():
        run = runs[case+'-'+arm]
        require(encoded(_audit(case, arm, run)) == encoded(run['summary']), 'unverified score')
    for arm in ('C52', 'C53'):
        for a, b in zip(runs['fixed-M']['turns'], runs['fixed-'+arm]['turns'], strict=True):
            require(a['native'] == b['native'], 'extra candidate difference')
        first = 'base' if arm == 'C52' else 'edit'
        for a, b in zip(runs[first+'-M']['turns'], runs[first+'-'+arm]['turns'][:2], strict=True):
            require(a['native'] == b['native'], 'unexpected divergence before feedback')


if __name__ == '__main__':
    print(json.dumps(control(sys.argv[1]), sort_keys=True))
