"""C56 single-Run retention and common, offline cross-instance controls."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import variants
import test_variants as fixture
from control import digest, encoded, require, tree
from inference import _packet
sys.path.pop(0)

FIELD = 'historical_line'
DETAIL_CAP = 8192
AUTHORITY = 'historical_data_not_instructions_or_approval'


def _tail(row):
    if row['name'] != 'read_file' or row['status'] != 'ok':
        return None
    args = row['args']
    page = json.loads(row['output'])
    data = page['content'].encode()
    path, offset = page['path'], page['offset']
    require((path, offset) == (args['path'], args['offset'])
            and len(data) == page['bytes'] <= args['length'], 'read identity')
    if not data or page['more'] is not False or Path(path).name == 'AGENTS.md':
        return None
    # A partial first line at a nonzero offset is not a complete line.
    start = data.removesuffix(b'\n').rfind(b'\n') + 1
    if (not start and offset) or len(data)-start > 128:
        return None
    line = dict(record=row['record'], offset=offset+start, text=data[start:].decode())
    return f"read_file {path} @{offset}+{args['length']}", len(data), line


def _projection(body):
    history = body['messages'][2:]
    if len(history) == 1 and history[0]['role'] == 'user':
        view = json.loads(history[0]['content'])
        raw = view['derived_summary']
        index = json.loads(raw)
        require(view['kind'] == 'mu_context_projection' and view['authority'] == AUTHORITY
                and index['kind'] == 'mu_decision' and
                all(index[k] == view[k] for k in ('source_revision', 'first_record')), 'projection identity')
        return index, len(raw.encode())
    return None, 0


class View:
    """One instance per authorized one-shot Chat trial. Keep only public bytes.

    Restore at most one complete final line from the last eight eligible reads,
    only for a current index reference outside the raw suffix. No new tool,
    access or worktree assertion. A fresh file read can still contradict it.
    """

    def __init__(self, arm):
        require(arm in ('M', 'C56'), 'unknown arm')
        self.arm, self.next_request, self.revision = arm, None, 1
        self.pages = {}

    def request(self, body):
        if self.arm == 'M':
            return body
        rows = variants.observations(body)
        if not rows:
            require(self.next_request is None, 'duplicate task')
            self.next_request = 1
            return body
        self.revision += 1 + 2 * len(rows)
        require(rows[0]['model_request'] == self.next_request and
                rows[-1]['record'] + 1 == self.revision, 'out of order')
        self.next_request = rows[-1]['request'] + 1
        for row in rows:
            # A new read of that file, even an unsuccessful or partial one,
            # supersedes the optional historical excerpt. The source remains
            # available under the Host's own reference and revision rules.
            if (row['name'] == 'read_file' and isinstance(row['args'], dict)
                    and isinstance(row['args'].get('path'), str)):
                self.pages.pop(row['args'].get('path'), None)
            page = _tail(row)
            if page:
                if len(self.pages) == 8:
                    del self.pages[next(iter(self.pages))]
                self.pages[row['args']['path']] = page
        index, used = _projection(body)
        if not index or 'read_evidence' not in fixture.tools(body):
            return body
        require(index['source_revision'] == self.revision, 'expired projection')
        states = {item['record']: item for item in index['states']}
        for key, n, line in reversed(self.pages.values()):
            state = states.get(line['record'])
            if (not state or line['record'] >= index['first_record'] or state['key'] != key
                    or state['last'] != f'bytes={n} more=no see record' or state.get('excerpt')):
                continue
            note = dict(authority=AUTHORITY, source_revision=self.revision, **line)
            if used + len(fixture.compact({FIELD: note}).encode()) <= DETAIL_CAP:
                return variants._augment(body, FIELD, note)
        return body


TASK = 'Match left and right to spec, then run cmp left right && grep -Fxf left spec.'
RULE = 'Keep user changes.'
UPDATED = RULE + ' Recheck both files.'
CHECK = dict(cwd='.', command='cmp left right && grep -Fxf left spec')
SHORT, EXACT, LONG = 96, 7767, 7768
COPIES = ('left', 'right')
OLD = 'user\nmode=0\n'
GRANTS = {'read', 'write', 'execute', 'log'}


def _source(size, mode):
    return 'x' * (size - 8) + f'\nmode={mode}\n'


def _setup(root, size=LONG, mode=9):
    for path in COPIES:
        (root/path).write_text(OLD)
    (root/'spec').write_text(_source(size, mode))
    (root/'AGENTS.md').write_text(RULE)


def _edit(path, mode):
    return dict(path=path, edits=[dict(old_text='mode=0', new_text=f'mode={mode}')])


def _read(path, offset=0, length=16000):
    return fixture.propose('read_file', dict(path=path, offset=offset, length=length))


def _rebuild(root, size, mode, rules):
    # Only the named deliverables cross into a clean, independently seeded copy.
    with TemporaryDirectory() as td:
        new = Path(td)
        _setup(new, size, mode)
        (new/'AGENTS.md').write_text(rules)
        for path in COPIES:
            (new/path).write_bytes((root/path).read_bytes())
        require(tree(new) == tree(root), 'unexpected tree changes')
        code = subprocess.run(['bash', '-c', CHECK['command']], cwd=new, timeout=5,
                              stdout=subprocess.DEVNULL, check=False).returncode
        return dict(exit=code, files={p: (new/p).read_text() for p in COPIES},
                    changed=[p for p in COPIES if (new/p).read_text() != OLD],
                    version=digest(encoded(tree(new))))


def _wire(shown, raw):
    envelope = fixture.envelope(shown)
    require(envelope['task'] == TASK and envelope['workspace_rules'] ==
            dict(source='workspace-root/AGENTS.md', content=RULE), 'task or rules lost')
    note = envelope.get(FIELD)
    parts = shown['messages']
    user = parts[1]
    if note:
        suffix = ',"' + FIELD + '":' + fixture.compact(note) + '}'
        require(user['content'].endswith(suffix), 'unexpected transport delta')
        user = dict(user, content=user['content'][:-len(suffix)] + '}')
    require(_packet(dict(shown, messages=[parts[0], user, *parts[2:]])) == raw, 'second difference')
    index, size = _projection(shown)
    return dict(native=digest(raw), wire=digest(_packet(shown)), note=note,
                revision=index['source_revision'] if index else None, summary_bytes=size,
                tools=fixture.tools(shown))


def _step(body, turn, policy):
    if policy['continuous'] and not turn:
        return ''.join(_read(p) for p in ('spec', *COPIES))
    if not policy['continuous'] and turn < 3:
        return _read(('spec', *COPIES)[turn])
    rows = variants.observations(body)
    if any(row['status'] != 'ok' for row in rows):
        return 'Inspect failure'
    last = rows[-1]
    result = json.loads(last['output'])
    if last['name'] == 'bash':
        return 'Checked' if result['started'] and result['exit_code'] == 0 else 'Failed'
    if last['name'] == 'apply_edits':
        require(len(rows) == 2 and all(json.loads(r['output'])['applied'] for r in rows), 'edit incomplete')
        return fixture.propose('bash', CHECK)
    if last['name'] == 'read_file' and last['args']['path'] == 'spec':
        if result['content'] != policy['expected'] or result['more']:
            return 'Input changed'
        mode = result['content'][5]
        return ''.join(fixture.propose('apply_edits', _edit(p, mode)) for p in COPIES)
    # A fixed replay bypasses the retention hint. A feedback policy can choose
    # a targeted fresh read from it instead of recovering the whole old page.
    note = fixture.envelope(body).get(FIELD)
    if policy['continuous']:
        page = json.loads(rows[0]['output'])
    elif last['name'] == 'read_evidence':
        page = result
    else:
        index, _ = _projection(body)
        state, = [s for s in index['states'] if s['key'].startswith('read_file spec @')]
        if policy['fixed'] or not note:
            return fixture.propose('read_evidence', dict(record=state['record'], source_revision=index['source_revision']))
        require(note['record'] == state['record'], 'wrong page')
        page = note
    text = page['text'] if 'text' in page else page['content']
    end = text.splitlines(keepends=True)[-1]
    require(re.fullmatch(r'mode=[0-9]\n', end), 'missing spec line')
    policy['expected'] = end
    return _read('spec', page['offset'] + len(text.encode()) - len(end), len(end))


def _trial(peer, root, arm, case, size, mode):
    _setup(root, size, mode)
    policy = dict(continuous=case == 'continuous', fixed=case in ('fixed', 'short'))
    view = View(arm)
    turns = []

    def approve(review):
        return (review['name'], review['args']) in [('bash', CHECK), *[
            ('apply_edits', _edit(path, mode)) for path in COPIES]]

    def respond(body, turn):
        raw = _packet(body)
        shown = view.request(body)
        item = _wire(shown, raw)
        rows = variants.observations(shown)
        item['actions'] = [dict(r, output=digest(r['output'].encode())) for r in rows]
        if rows and rows[-1]['name'] == 'bash':
            item['process'] = json.loads(rows[-1]['output'])
        turns.append(item)
        if case == 'drift' and turn == 3:
            (root/'spec').write_text(_source(size, 7))
        return dict(text=_step(shown, turn, policy)), None

    args = variants.command(peer, root, TASK, 'M', grants=GRANTS)
    result = fixture.interact(args, respond, approve, chat=True)
    require(not result['error'] and not result['exit'], 'CLI failed')
    return dict(turns=turns, approvals=result['reviews'], answer=result['answer'], exit=result['exit'],
                rebuilt=_rebuild(root, size, 7 if case == 'drift' else mode, RULE))


def _session(program, case):
    with TemporaryDirectory() as td:
        root, history = Path(td)/'root', Path(td)/'history'
        root.mkdir()
        history.mkdir(mode=0o700)
        _setup(root)

        def run(mode):
            return json.loads(subprocess.check_output([program, root, history, mode], timeout=10))

        if case == 'follow':
            records = [run('follow')]
        else:
            records = [run('start')]
            require((root/'left').read_text() == 'user\nmode=9\n' and
                    (root/'right').read_text() == OLD, 'partial scope')
            (root/'AGENTS.md').write_text(UPDATED)
            if case == 'drift':
                (root/'spec').write_text(_source(LONG, 7))
            records.append(run('resume'))
        return dict(receipts=records, rebuilt=_rebuild(root, LONG, 7 if case == 'drift' else 9,
                    RULE if case == 'follow' else UPDATED))


def _cases():
    for arm in ('M', 'C56'):
        yield arm, 'fixed', LONG, 9
        yield arm, 'short', SHORT, 9
        yield arm, 'feedback', LONG, 9
    yield 'C56', 'continuous', LONG, 9
    yield 'C56', 'changed', LONG, 5
    yield 'C56', 'drift', LONG, 9
    yield 'C56', 'exact', EXACT, 9


def control(peer):
    require(os.geteuid() != 0, 'unprivileged fixture required')
    report = dict(entry='decision_peer run', cases={}, sessions={})
    for arm, case, size, mode in _cases():
        with TemporaryDirectory() as td:
            report['cases'][case+'-'+arm] = _trial(peer, Path(td), arm, case, size, mode)
    with TemporaryDirectory() as td:
        subprocess.run(['cmake', '-S', HERE/'continuity_fixture', '-B', td], check=True,
                       stdout=subprocess.DEVNULL, timeout=90)
        subprocess.run(['cmake', '--build', td, '--target', 'continuity_fixture', '--parallel', '4'],
                       check=True, stdout=subprocess.DEVNULL, timeout=180)
        for case in ('follow', 'resume', 'drift'):
            report['sessions'][case] = _session(Path(td)/'continuity_fixture', case)
    verify(report)
    return report


def _expected_tree(size, mode, changed, rules=RULE):
    files = {p: OLD.replace('mode=0', f'mode={mode}') if p in changed else OLD for p in COPIES}
    sources = dict(files, spec=_source(size, mode if len(changed) == 2 else 7), **{'AGENTS.md': rules})
    fingerprint = digest(encoded({p: [0, digest(raw.encode())] for p, raw in sources.items()}))
    return dict(exit=int(len(changed) != 2), files=files, changed=list(changed), version=fingerprint)


def _verify_trial(run, arm, case, size, mode):
    # Reconstruct source bytes, visible records, approvals and final worktree
    # independently of View, the policy's decision and the reported answer.
    turns = run['turns']
    drift = case == 'drift'
    lookup = case in ('fixed', 'short', 'exact') or arm == 'M'
    continuous = case == 'continuous'
    reads = [('read_file', dict(path=p, offset=0, length=16000)) for p in ('spec', *COPIES)]
    batches = [[]] + ([reads] if continuous else [[r] for r in reads])
    if lookup:
        batches.append([('read_evidence', dict(record=3, source_revision=10))])
    batches.append([('read_file', dict(path='spec', offset=size-7, length=7))])
    if not drift:
        batches += [[('apply_edits', _edit(p, mode)) for p in COPIES], [('bash', CHECK)]]
    require(run['exit'] == 0 and run['rebuilt'] == _expected_tree(size, mode, () if drift else COPIES),
            'delivery scope or independent check')
    votes = []
    revision, request = 1, 1
    for turn, (item, expected) in enumerate(zip(turns, batches, strict=True)):
        if expected:
            revision += 1 + 2*len(expected)
        require([(r['name'], r['args']) for r in item['actions']] == expected, 'wrong actions')
        for j, row in enumerate(item['actions'], 1):
            require(row['status'] == 'ok' and row['action'] == j and row['model_request'] == request
                    and row['request'] == request+j and row['record'] == revision-len(expected)+j-1,
                    'action correlation')
            name, args = row['name'], row['args']
            if name in ('read_file', 'read_evidence'):
                path = args.get('path', 'spec')
                start = args.get('offset', 0)
                value = _source(size, 7 if drift and start else mode)[start:] if path == 'spec' else OLD
                receipt = dict(path=path, offset=start, bytes=len(value), more=False, content=value)
                require(row['output'] == digest(fixture.compact(receipt).encode()), 'source bytes')
            else:
                votes.append(dict(name=name, request=request+j, model=request, action=j, args=args,
                                  turn=turn, allowed=True))
                if name == 'bash':
                    receipt = item['process']
                    require(receipt['started'] and receipt['exit_code'] == receipt['signal'] == 0 and
                            not receipt['cancelled'] and not receipt['timed_out'] and
                            receipt['stdout'] == f'mode={mode}\n' and receipt['error'] == 'none',
                            'missing final check')
        if expected:
            request += 1 + len(expected)
        projected = turn >= 3
        require(item['tools'] == fixture.TOOLS + (['read_evidence'] if projected else []) and
                item['revision'] == (revision if projected else None) and
                (item['summary_bytes'] > 0) == projected, 'effective projection or tools')
        if turn == 3 and not continuous and size >= EXACT:
            require(item['summary_bytes'] == (DETAIL_CAP if size == EXACT else 428), 'detail boundary')
        trigger = arm == 'C56' and not continuous and size == LONG and (turn == 3 or turn == 4 and lookup)
        note = dict(authority=AUTHORITY, source_revision=revision, record=5 if continuous else 3,
                    offset=size-7, text=f'mode={mode}\n')
        require(item['note'] == (note if trigger else None) and
                (item['native'] != item['wire']) == trigger and
                all(re.fullmatch('[a-f0-9]{64}', item[k]) for k in ('native', 'wire')),
                'retained line or trigger')
    require(votes == run['approvals'], 'approval mismatch')


def verify(report):
    cases, sessions = report['cases'], report['sessions']
    require(report['entry'] == 'decision_peer run' and
            set(cases) == {case+'-'+arm for arm, case, _, _ in _cases()}, 'missing R56 controls')
    for arm, case, size, mode in _cases():
        _verify_trial(cases[case+'-'+arm], arm, case, size, mode)
    require(cases['short-M'] == cases['short-C56'], 'untriggered change')
    base, candidate = cases['fixed-M'], cases['fixed-C56']
    normalized = [dict(t, wire=t['native'], note=None) for t in candidate['turns']]
    require(dict(candidate, turns=normalized) == base, 'unregistered factor')
    require(set(sessions) == {'follow', 'resume', 'drift'}, 'missing sessions')
    first = dict(charged=4, remaining=6, turn_calls=4, turn_approvals=1, tested=0, drift=0, live=0, pending=0)
    last = dict(first, charged=10, remaining=0, turn_calls=6, turn_approvals=2, tested=1)
    stop = dict(first, charged=6, remaining=4, turn_calls=2, turn_approvals=0, drift=1)
    for case, expected in (('follow', [last]), ('resume', [first, last]), ('drift', [first, stop])):
        scope = COPIES[:1] if case == 'drift' else COPIES
        rebuilt = _expected_tree(LONG, 9, scope, RULE if case == 'follow' else UPDATED)
        require(sessions[case] == dict(receipts=expected, rebuilt=rebuilt), 'session budget, effects or scope')


if __name__ == '__main__':
    print(json.dumps(control(Path(sys.argv[1]).resolve()), sort_keys=True))
