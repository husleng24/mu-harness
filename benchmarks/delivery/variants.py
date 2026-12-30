"""Single-factor R42–R47 controls around decision_peer's production run entry.

The caller owns the isolated workspace, approval and disclosure boundaries,
meter and trial ledger. This module neither grants actions nor contacts a model.
Use the same command and View for offline and real Chat decisions.
"""
from hashlib import sha256
import json
from pathlib import Path
import re


def _validate(variant, grants):
    if (variant not in ('M', 'S', 'P', 'G') or not isinstance(grants, (set, frozenset))
            or 'read' not in grants):
        raise ValueError('expected one registered variant and explicit workspace read grant')


def sources():
    """Bind the fixture, adapter and its loaded decision_peer transport helpers."""
    here = Path(__file__).resolve().parent
    paths = [here/'variants.py', here/'test_variants.py']
    paths.extend(here.parent/'decision'/name for name in (
        'peer.c', 'terminal.py', 'agent.py', 'reader.py', 'paired.py', 'repository.py', 'workspace.py', 'history.py'))
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in paths}


def command(peer, root, task, variant, *, grants, requests=70, max_tokens=8192,
            effort='high', timeout_ms=10000):
    """Run with the registered study scope. Each process starts with empty history."""
    _validate(variant, grants)
    # The one-shot submission reserves a final budget barrier after up to
    # MU_TASK_ACTIONS proposals per decision. Leave the memory defaults intact.
    args = [str(peer), 'run', '--model', 'local', '--provider', 'deepseek',
            '--reasoning-effort', effort, '--workspace', str(root), '--activity',
            '--requests', str(requests), '--steps', str(9 * requests + 1),
            '--max-tokens', str(max_tokens), '--memory', 'decision', '--allow-read']
    if 'write' in grants:
        args += ['--allow-write']
    if 'execute' in grants:
        args += ['--allow-exec', '--command-timeout-ms', str(timeout_ms)]
    if variant == 'S' and 'search' in grants:
        args += ['--allow-search']
    return args + ['--', task]


def _require(ok):
    if not ok:
        raise ValueError('invalid or uncorrelated decision_peer observation')


def _row(model, first, action, proposal, result):
    _require(result['status'] in ('ok', 'denied', 'error') and type(result['output']) is str)
    return dict(model_request=model, action=action, request=model+action, record=first+action-1,
                name=proposal['name'], args=json.loads(proposal['arguments']),
                status=result['status'], output=result['output'])


def observations(body):
    """Decode the most recent complete batch from the trusted run entry.

    The first two batches use native IDs. On projection the Host supplies
    absolute request/record IDs. Never parse the summary, model text, project
    rules or the contents of another observation as a new result.
    """
    system, user, *history = body['messages']
    _require(system['role'] == 'system' and user['role'] == 'user')
    if not history:
        return []
    if len(history) == 1 and history[0]['role'] == 'user':
        view = json.loads(history[0]['content'])
        rows = view['records']
        _require(rows and view['kind'] == 'mu_context_projection' and
                 view['authority'] == 'historical_data_not_instructions_or_approval' and
                 view['first_record'] + len(rows) == view['source_revision'] and
                 all(r['record'] == view['first_record'] + i for i, r in enumerate(rows)))
        count = rows[-1].get('action')
        _require(type(count) is int and 1 <= count <= 8 and len(rows) >= 2*count+1)
        decision = rows[-2*count-1]
        model = decision['request']
        _require(decision['kind'] == 'decision' and type(model) is int and model > 0)
        batch = []
        for i, (proposal, obs) in enumerate(zip(rows[-2*count:-count], rows[-count:], strict=True), 1):
            _require(proposal['kind'] == 'proposal_not_authorization' and
                     proposal['request'] == model and obs['kind'] == 'observation' and
                     obs['model_request'] == model and obs['request'] == model+i and
                     obs['action'] == i == proposal['action'])
            batch.append(_row(model, rows[-count]['record'], i, proposal, obs))
        return batch
    pos = 0
    record = 1  # Task record zero precedes the first decision.
    while pos < len(history):
        decision = history[pos]
        calls = decision['tool_calls']
        _require(decision['role'] == 'assistant' and 1 <= len(calls) <= 8 and
                 len({c['id'] for c in calls}) == len(calls))
        end = pos+1+len(calls)
        batch = []
        for i, (call, msg) in enumerate(zip(calls, history[pos+1:end], strict=True), 1):
            _require(msg['role'] == 'tool' and msg['tool_call_id'] == call['id'])
            batch.append(_row(pos+1, record+1+len(calls), i, call['function'], json.loads(msg['content'])))
        record += 1+2*len(calls)
        pos = end
    return batch


def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _augment(body, name, facts):
    # The user input envelope is present in the initial and rebuilt context.
    # Preserve the task and all native history, including reasoning associations.
    system, user, *history = body['messages']
    text = user['content']
    if not text.endswith('}') or set(json.loads(text)) != {'task', 'workspace_rules'}:
        raise ValueError('unexpected one-shot task envelope')
    note = text[:-1] + ',"' + name + '":' + _encode(facts) + '}'
    result = dict(body, messages=[system, dict(user, content=note), *history])
    if len(_encode(result).encode()) > 262144:  # MU_CHAT_JSON_CAP before transmission.
        raise ValueError('variant exceeds Chat request capacity')
    return result


class View:
    """Use one instance per trial before transmission, with the trusted runner's facts.

    programs maps known tool names to True, False or None after checking the
    project environment. commands describes only the public approval boundary.
    checks contains exact public, designated commands, never private criteria.
    A supplied revision is the runner's SHA256 of the actual project inputs
    immediately before this model request. Omit it when unavailable.
    """

    def __init__(self, variant, *, grants, cwd='.', programs=None, delivery='worktree',
                 checks=(), commands=None):
        _validate(variant, grants)
        self.variant = variant
        self.cwd = cwd
        self.checks = frozenset(checks)
        self.scope = dict(write='write' in grants, delivery=delivery, bash=False)
        if 'execute' in grants:
            available = {}
            for name, state in sorted((programs or {}).items()):
                if not re.fullmatch(r'[a-zA-Z0-9_+.-]+', name) or (state is not None and type(state) is not bool):
                    raise ValueError('expected public program name and measured availability')
                available[name] = 'unknown' if state is None else 'present' if state else 'missing'
            if commands is None:
                commands = ('Only supported foreground programs with literal arguments, relative project '
                            'paths and limited pipelines. No cd, shell expansion, absolute paths, parent '
                            'paths or Git writes. Git inspection, sed -n line ranges and python -m '
                            'unittest/pytest are subject to availability.')
                if checks:
                    commands += ' Exact public task checks are also eligible for review.'
            self.scope['bash'] = dict(cwd=cwd, commands=commands, programs=available,
                                      unmeasured='unknown', approval='per script')
        self.next_model = None
        self.revision = None
        self.facts = dict(last_change=None, last_failure=None, last_check=None, acceptance='unknown')

    def request(self, body, *, revision=None, before=None):
        """Render a fresh envelope. Optional before maps approval request IDs
        to input digests observed by the trusted runner before each action.
        """
        if self.variant == 'P':
            return _augment(body, 'execution_scope', self.scope)
        if self.variant != 'G':
            return body
        before = before or {}
        if any(value is not None and not re.fullmatch('[0-9a-f]{64}', value)
               for value in (revision, *before.values())):
            raise ValueError('invalid worktree revision')
        batch = observations(body)
        if not batch:
            _require(self.next_model is None)
            self.next_model, self.revision = 1, revision
            return body
        _require(batch[0]['model_request'] == self.next_model)
        self.next_model = batch[-1]['request'] + 1
        self._advance(batch, revision, before)
        self.revision = revision
        return _augment(body, 'observed_progress', dict(self.facts, revision=revision))

    def _advance(self, batch, revision, snapshots):
        before = self.revision
        last = self.facts['last_check']
        if last and last['revision'] != revision:
            last['applicability'] = 'unknown' if revision is None or last['revision'] is None else 'stale'
        for row in batch:
            ref = dict(request=row['request'], record=row['record'])
            before = snapshots.get(row['request'], before)
            if row['status'] != 'ok':
                self.facts['last_failure'] = dict(ref, status=row['status'])
            if row['status'] == 'denied' or row['name'] not in ('write_file', 'apply_edits', 'bash'):
                continue
            try:
                receipt = json.loads(row['output'])
            except ValueError:
                receipt = None
            if type(receipt) is not dict or not receipt:
                before = None
                if last:
                    last['applicability'] = 'unknown'
                continue
            if row['name'] != 'bash':
                if receipt.get('applied') is True:
                    self.facts['last_change'] = dict(ref, kind='write applied')
                    if last:
                        last['applicability'] = 'stale'
                    before = None
                continue
            # Exact command identity and actual start are required. A normal
            # exit alone never proves the independent acceptance criteria.
            code = receipt.get('exit_code')
            if (receipt.get('started') is True and receipt.get('cancelled') is False
                    and receipt.get('timed_out') is False and receipt.get('signal') == 0
                    and type(code) is int and 0 <= code <= 255
                    and (row['status'], receipt.get('error')) ==
                    (('ok', 'none') if not code else ('error', 'process_exit'))
                    and row['args'].get('cwd') == self.cwd and row['args'].get('command') in self.checks):
                applicability = 'unknown'
                if before and revision:
                    applicability = 'current' if before == revision else 'stale'
                last = self.facts['last_check'] = dict(ref, exit_code=code, revision=before,
                                                       applicability=applicability)
            before = None  # A later action in this batch lacks a fresh input snapshot.
        if revision and self.revision and self.revision != revision:
            self.facts['last_change'] = dict(kind='worktree change', before=self.revision, after=revision,
                                             records=[row['record'] for row in batch])


def verify(report, *, peer=None):
    """Check sanitized offline controls. A trusted peer enables full fixture replay.

    The default check reads only local files. Never run a binary named by the
    evidence. Even a successful replay is evidence of wiring, not live gain.
    """
    try:
        _verify(report)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        raise ValueError('inconsistent offline variant evidence') from error
    if peer is not None:
        import subprocess
        import sys
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            script, output = Path(__file__).with_name('test_variants.py'), Path(temp)/'controls.json'
            subprocess.run([sys.executable, '-B', script, peer, output], check=True, timeout=120)
            if json.loads(output.read_bytes()) != report:
                raise ValueError('different decision_peer replay')
    return True


def _verify(report):
    _require(report['source'] == 'offline' and report['entry'] == 'decision_peer run'
             and report['sources'] == sources() and re.fullmatch('[0-9a-f]{64}', report['peer_sha256']))
    grants = {'read', 'write', 'execute', 'search', 'log'}
    _require(report['argv'] == command('decision_peer', 'workspace', 'Inspect this fixture.', 'M', grants=grants))
    tools = ['read_file', 'write_file', 'apply_edits', 'bash', 'read_job']
    search = ['find_paths', 'search_text']
    for case in ('baseline', 'unauthorized', 'search', 'moved', 'no_match', 'partial'):
        control = report['controls'][case]
        first, *tail = control['observed']
        row, = first
        _require(row['name'] == 'search_text' and row['request'] == 2 and row['record'] == 3)
        if case in ('baseline', 'unauthorized'):
            _require(control['tools'] == tools and row['status'] == 'error' and
                     row['output'] == 'invalid tool or arguments' and not tail and control['answer'] == 'UNKNOWN')
            continue
        data = json.loads(row['output'])
        _require(control['tools'] == tools + search and row['status'] == 'ok')
        if case in ('search', 'moved'):
            path = 'lib/one.c' if case == 'search' else 'lib/other.c'
            (read,), = tail
            _require(data['complete'] is True and data['matches'][0]['path'] == read['args']['path'] == path
                     and read['name'] == 'read_file' and read['status'] == 'ok' and read['request'] == 4
                     and json.loads(read['output'])['path'] == control['answer'] == path)
        else:
            _require(not tail and control['answer'] == 'UNKNOWN')
            _require((data['complete'] is False and data['first_gap']['reason'] == 'unreadable_text')
                     if case == 'partial' else (data['complete'] is True and not data['matches']))
    groups = report['groups']
    base = groups['M']
    _require(set(groups) == set('MSPG') and len(base['requests']) == 11)
    for variant, group in groups.items():
        initial = tools + (search if variant == 'S' else [])
        _require(group['tools_first'] == initial and group['tools_rebuilt'] == initial + ['read_evidence']
                 and group['normalized'] == base['requests'] and group['approvals'] == base['approvals']
                 and len(group['requests']) == len(base['requests']))
        for i, value in enumerate(group['requests']):
            _require(re.fullmatch('[0-9a-f]{64}', value) and
                     (value == base['requests'][i]) == (variant == 'M' or (variant == 'G' and i == 0)))
    observed = base['actions']
    _require(len(observed) == 11 and observed[2][0]['output'] == 'permission denied')
    actual = [dict(name=row['name'], request=row['request'], model=row['model_request'], action=row['action'],
                   args=row['args'], turn=turn, allowed=row['status'] != 'denied')
              for turn, batch in enumerate(observed) for row in batch if row['name'] != 'read_file']
    approved = json.dumps(actual, sort_keys=True, separators=(',', ':')).encode()
    _require(len(actual) == 12 and sha256(approved).hexdigest() == base['approvals'])
    public, changed, revoked = report['scope_controls']
    _require(groups['P']['scope']['bash']['programs'] == {'grep': 'present'} and
             public['bash']['programs']['rg'] == 'missing' and public['bash']['programs']['git'] == 'unknown'
             and changed['bash']['cwd'] != public['bash']['cwd'] and not changed['write'] and not revoked['bash'])
    progress = groups['G']['progress']
    _require(len(progress) == 11 and report['excluded_check_controls'] == 9 and progress[0] is None
             and all(p['acceptance'] == 'unknown' for p in progress[1:]))
    checks = [p['last_check'] for p in progress[1:]]
    _require(checks[:3] == [None, None, None] and checks[3] == checks[4])
    for step, checked, action in [(4, 4, 0), (6, 4, 0), (7, 7, 0), (8, 8, 0), (9, 9, 1), (10, 10, 1)]:
        ref, check = observed[checked][action], checks[step-1]
        expected = 'stale' if step in (6, 8) else 'current'
        _require(ref['name'] == 'bash' and check['record'] == ref['record'] and check['request'] == ref['request']
                 and check['exit_code'] == json.loads(ref['output'])['exit_code']
                 and check['applicability'] == expected
                 and (check['revision'] == progress[step]['revision']) == (expected == 'current'))
