"""R58 single-trial transport and trusted, synthetic decision_peer controls."""
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from control import digest, encoded, git, require, tree, version
import receipts
import variants
from r51_r57 import continuity, locate, verify_checks
from inference import _packet
from test_variants import compact, envelope, interact, propose, tools
from terminal import chat_packet, reply

FIELDS = dict(M=None, C52='source_links', C53='read_reference', C54='public_checks',
              C55='failure_evidence', C56='historical_line')
GRANTS = frozenset(('read', 'write', 'execute', 'log'))


def _hash(obj):
    return digest(encoded(obj))


def _view(arm, checks, binding):
    if arm in verify_checks.KEYS:
        return verify_checks.View(arm, checks, **binding)
    if arm == 'C56':
        return continuity.View(arm)
    return locate.View(arm, grants=GRANTS)


def _wire(body, shown, arm):
    """Require byte equality after undoing exactly the allowed envelope addition."""
    raw, packet = _packet(body), _packet(shown)
    note = envelope(shown).get(FIELDS[arm])
    restored = deepcopy(shown)
    if note is not None:
        user = restored['messages'][1]
        suffix = ',"' + FIELDS[arm] + '":' + compact(note) + '}'
        require(user['content'].endswith(suffix), 'invalid field encoding')
        user['content'] = user['content'][:-len(suffix)] + '}'
    require(raw == _packet(restored), 'unexpected additional transport change')
    return packet, dict(native=digest(raw), sent=digest(packet), note=_hash(note) if note else None,
                        wire_bytes=len(packet))


def run(peer, root, task, arm, checks, *, authorize, preserve, exchange, binding=None, stable=(), observe=None):
    """Drive one fresh peer. The trusted caller owns isolation, budgets and durability.

    preserve(event) must positively acknowledge each reservation before the
    transport or an approved effect can proceed. exchange(bytes, zero_based_turn)
    returns a native Chat completion. Optional observe(event) acknowledges a
    published result before the next dispatch. The batch revision only names
    the endpoint after all actions in that decision. The caller
    certifies the transient-write exclusion for exact (cwd, command) pairs in
    stable. Never infer that property solely from equal endpoint hashes.
    """
    require(os.geteuid() != 0 and arm in FIELDS, 'unprivileged registered arm required')
    checks = tuple(checks)
    view = _view(arm, checks, binding or {})
    args = variants.command(peer, root, task, 'M', grants=GRANTS)
    policy = _hash(args[1:args.index('--workspace')] + args[args.index('--workspace')+2:])
    initial = version(root)
    before, covered, votes, seen, requests = {}, [], [], [], []

    def gate(kind, event):
        receipt = dict(kind=kind, arm=arm, policy=policy, initial=initial, **event)
        require(preserve(deepcopy(receipt)) is True, 'missing durable acknowledgement')

    def review(item):
        name, params = item['name'], item['args']
        key = params.get('cwd'), params.get('command')
        stamp = before[item['request']] = version(root)
        approved = authorize(deepcopy(item))
        require(type(approved) is bool, 'missing approval decision')
        vote = dict(request=item['request'], model=item['model'], action=item['action'],
                    name=name, allowed=approved, before=stamp, signature=_hash([name, params]),
                    check=checks.index(key) if name == 'bash' and key in checks else None)
        require(requests[-1]['model'] == vote['model'], 'decision mismatch')
        gate('review', dict(vote=vote, sent=requests[-1]['sent']))
        require(version(root) == stamp, 'workspace changed during review')
        if approved and name == 'bash' and key in stable:
            covered.append(item['request'])
        votes.append(vote)
        return approved

    def respond(body, turn):
        original = deepcopy(body)
        files = tree(root)
        revision = _hash(files)
        rows = variants.observations(original)
        if observe is not None:
            for row in rows:
                event = dict(request=row['request'], model=row['model_request'], name=row['name'],
                             status=row['status'], record=row['record'], batch_revision=revision,
                             output=digest(row['output'].encode()), arguments=_hash(row['args']))
                require(observe(event) is True, 'missing observation acknowledgement')
        model = rows[-1]['request'] + 1 if rows else 1
        if arm in verify_checks.KEYS:
            shown = view.request(body, revision=revision, before=before, covered=covered)
        elif arm == 'C56':
            shown = view.request(body)
        else:
            shown = view.request(body, revision=revision, before=before, files=files)
        before.clear()
        covered.clear()
        packet, event = _wire(original, shown, arm)
        event.update(model=model, revision=revision, tools=tools(original),
                     rules=_hash(envelope(original)['workspace_rules']))
        gate('dispatch', event)
        require(version(root) == revision, 'workspace changed before dispatch')
        requests.append(event)
        seen.extend(rows)
        return dict(completion=exchange(packet, turn)), None

    result = interact(args, respond, review, chat=True)
    require(not result['error'] and result['exit'] == 0, 'incomplete peer')
    final = version(root)
    actions = receipts.actions(result['diagnostic'], votes, final)
    for event, row in zip(actions, seen, strict=True):
        require(all(event[k] == row[k] for k in ('request', 'action', 'name', 'status'))
                and event['model'] == row['model_request'], 'unmatched observation')
        if event['signature']:
            require(event['signature'] == _hash([row['name'], row['args']]), 'approval mismatch')
        if event['exit'] is not None:
            require(event['exit'] == verify_checks.decode(row['output']).get('exit_code'), 'exit mismatch')
        event.update(record=row['record'], output=digest(row['output'].encode()),
                     arguments=_hash(row['args']))
    return dict(arm=arm, initial=initial, final=final, policy=policy, requests=requests,
                actions=actions, answer=digest(result['answer'].encode()))


# All project inputs below are literal trusted fixtures. No project script runs.
GREP = 'git grep -n fn'
REGRESSION = "grep -qx 'from lib import fn' test.py"
RULE = 'Preserve user edits.'
TASK = 'Read spec and update the imported function. Check the public constraint and regression.'
SOURCE = 'def fn():\n    return {}\n'


def _fixture(expected):
    return {'spec': 'x' * 7760 + '\nmode=2\n', 'lib.py': SOURCE.format(1),
            'test.py': 'from lib import fn\n', 'target': f'    return {expected}\n', 'AGENTS.md': RULE}


def _check(paged):
    noise = "printf '%3500s\\n' x; " if paged else ''
    return ("grep -Fqx -f target lib.py || { " + noise + "printf 'AssertionError: '; cat target; "
            + noise + 'exit 1; }')


def _read(path):
    return propose('read_file', dict(path=path, offset=0, length=16000))


def _edit(old, new):
    return verify_checks.edit('lib.py', SOURCE.format(old), SOURCE.format(new))


def _fake(check):
    """A bounded policy driven only by received observations, including the log page."""
    value = None
    repair = False

    def decide(body):
        nonlocal value, repair
        rows = variants.observations(body)
        bash = verify_checks.bash
        if not rows:
            return _read('spec')
        row, = rows
        name, status = row['name'], row['status']
        result = verify_checks.decode(row['output'])
        if name == 'bash' and row['args']['command'] == check and result.get('exit_code') == 1:
            log = envelope(body)['failure_evidence']['log']
            return propose('read_job', dict(job=log['job'], stream='stdout',
                           offset={'from': 0, 'find': 'AssertionError:'}, limit=96))
        if status != 'ok':
            return 'unresolved'
        if name == 'read_job':
            match = re.search(r'AssertionError: +return ([0-9])', result['escaped_bytes'])
            if not match:
                return 'unresolved'
            repair, value = True, int(match[1])
            return _read('lib.py')
        if name == 'read_file':
            if result['path'] == 'spec':
                value = int(result['content'].splitlines()[-1].removeprefix('mode='))
                return bash(GREP)
            old = int(result['content'].split()[-1])
            return _edit(old, value)
        if name == 'apply_edits':
            return bash(check)
        if name == 'bash':
            command = row['args']['command']
            if command == GREP and 'lib.py:1:def fn' in result['stdout']:
                return _read('lib.py')
            if command == check and repair:
                return bash(REGRESSION)
            if command == REGRESSION and repair:
                return 'complete'
        return 'unresolved'

    return decide


def _trial(peer, arm, expected, paged):
    files = _fixture(expected)
    check = _check(paged)
    checks = (('.', check), ('.', REGRESSION))
    bash = verify_checks.bash
    fixed = [_read('spec'), bash(GREP), _read('lib.py'), _edit(1, 2), bash(check),
             _read('lib.py'), _edit(2, 3), bash(check), bash(REGRESSION), 'complete']
    decide = _fake(check)
    sent, facts, gates, observed = [], [], [], []

    def exchange(packet, turn):
        body = json.loads(packet)
        sent.append(digest(packet))
        facts.append(envelope(body).get(FIELDS[arm]))
        text = decide(body) if paged else fixed[turn]
        return json.loads(chat_packet(reply(text, turn)['response']))

    def authorize(item):
        name, params = item['name'], item['args']
        if name == 'bash':
            return params['cwd'] == '.' and params['command'] in (GREP, check, REGRESSION)
        if name == 'read_job':
            return paged and params['limit'] == 96 and params['stream'] == 'stdout'
        return name == 'apply_edits' and params['path'] == 'lib.py'

    def preserve(event):
        gates.append(event)
        return True

    def observe(event):
        observed.append(event)
        return True

    with TemporaryDirectory() as td:
        root = Path(td)
        for path, data in files.items():
            (root/path).write_text(data)
        git(root, 'init', '-q')
        git(root, 'add', '--', 'lib.py', 'test.py')
        binding = dict(scope='trusted fixture files', actor=_hash([os.getuid(), os.getgid()]),
                       environment=_hash([digest(Path('/usr/bin', p).read_bytes())
                                          for p in ('bash', 'grep', 'git', 'cat')]))
        result = run(peer, root, TASK + ' ' + compact(checks), arm, checks, authorize=authorize,
                     preserve=preserve, exchange=exchange, observe=observe, binding=binding,
                     stable=checks + (('.', GREP),))
        require(sent == [r['sent'] for r in result['requests']], 'unexpected dispatch')
        with TemporaryDirectory() as clean:
            copy = Path(clean)
            for path, data in files.items():
                (copy/path).write_text(data)
            (copy/'lib.py').write_bytes((root/'lib.py').read_bytes())
            require(tree(root) == tree(copy), 'unexpected change')
            result['recheck'] = [subprocess.run(['/bin/bash', '-c', cmd], cwd=copy, timeout=5,
                                 stdout=subprocess.DEVNULL).returncode for _, cmd in checks]
    result.update(facts=facts, gates=_hash(gates), observations=_hash(observed))
    return result


def control(peer):
    """Run all arms with fixed decisions and two feedback-dependent repairs."""
    fixed = [_trial(peer, arm, 3, False) for arm in (*FIELDS, 'M')]
    feedback = [_trial(peer, 'C55', expected, True) for expected in (3, 4)]
    return dict(fixed=fixed, feedback=feedback)


def _expected_facts(row, arm, expected, paged):
    """Recover key facts from the fixture and ordered actions, without running a View."""
    facts = row['facts']
    present = [i for i, f in enumerate(facts) if f is not None]
    positions = {'M': [], 'C52': [2], 'C53': [1, 3, 6], 'C54': list(range(5, 10)),
                 'C55': list(range(5, 10 + paged)), 'C56': list(range(4, 10))}
    require(present == positions[arm], 'missing or premature fact')
    for turn in present:
        fact = facts[turn]
        revision = row['requests'][turn]['revision']
        if arm == 'C52':
            require(fact == dict(request=4, record=6, version=revision, symbol='fn',
                         scope='visible_git_grep_lines_only', possible_imports=[
                             dict(path='lib.py', definitions=[1], imports=[
                                 dict(path='test.py', line=1, hits=[1])])]), 'wrong search link')
        elif arm == 'C53':
            path = 'spec' if turn == 1 else 'lib.py'
            data = (_fixture(expected)[path] if turn < 6 else SOURCE.format(2)).encode()
            require(fact == dict(request=2*turn, record=3*turn, path=path, offset=0,
                                 bytes=len(data), sha256=digest(data), current_file='matches'),
                    'wrong read range or version')
        elif arm == 'C54':
            states = [('failed', 'unrun'), ('failed', 'unrun'), ('stale', 'unrun'),
                      ('passed', 'unrun'), ('passed', 'passed')][turn-5]
            require(fact['current'] == revision and fact['scope'] == 'trusted fixture files'
                    and all(fact[k] == facts[5][k] and re.fullmatch('[a-f0-9]{64}', fact[k])
                            for k in ('actor', 'environment')), 'check binding')
            for i, (item, state) in enumerate(zip(fact['items'], states, strict=True)):
                proof = dict(cwd='.', command=(REGRESSION if i else _check(False)), state=state)
                if state != 'unrun':
                    action = row['actions'][4 if turn < 8 else 7+i]
                    proof.update(start=action['before'], end=action['after'], request=action['request'],
                                 record=action['record'], exit=action['exit'],
                                 outcome='failed' if action['exit'] else 'passed')
                require(item == proof, 'wrong check state')
        elif arm == 'C55':
            require(fact['request'] == 10 and fact['record'] == 15 and fact['exit'] == 1
                    and fact['command'] == _check(paged) and fact['cwd'] == '.', 'wrong failure')
            publication = 18 if paged and turn >= 6 else 15
            require(fact['published'] == publication, 'wrong publication')
            if paged:
                job = facts[5]['log']['job']
                log = dict(job=job, streams=['stdout'], access='per_page_approval')
                if turn >= 6:
                    log['last_page'] = 'published'
                require(re.fullmatch('[a-f0-9]{16}', job) and fact['log'] == log, 'wrong page')
            if turn < 7 + paged:
                quote = dict(stream='stdout', excerpt=f'AssertionError:     return {expected}')
                if paged:
                    quote = None if turn == 5 else dict(quote, page_request=12, start=3501)
                require(fact['context'] == 'visible' and fact['diagnostic'] == quote, 'wrong quote')
            else:
                require(fact['context'] == 'removed' and 'diagnostic' not in fact
                        and fact['read_evidence'] == dict(record=publication, source_revision=3*turn+1),
                        'wrong retained reference')
        elif arm == 'C56':
            require(fact == dict(authority=continuity.AUTHORITY, record=3, text='mode=2\n',
                                 offset=7761, source_revision=turn*3+1), 'wrong historical evidence')


def _verify_trial(row, arm, expected, paged):
    """Reconstruct the expected versions, approval signatures and check exits."""
    def revision(number):
        files = dict(_fixture(expected), **{'lib.py': SOURCE.format(number)})
        return _hash({k: [0, digest(v.encode())] for k, v in files.items()})

    check = _check(paged)
    checks = (('.', check), ('.', REGRESSION))
    args = variants.command('', '', TASK + ' ' + compact(checks), 'M', grants=GRANTS)
    index = args.index('--workspace')
    require(row['arm'] == arm and row['initial'] == revision(1) and row['final'] == revision(expected)
            and row['policy'] == _hash(args[1:index] + args[index+2:])
            and row['recheck'] == [0, 0] and row['answer'] == digest(b'complete'), 'trial mismatch')
    _expected_facts(row, arm, expected, paged)
    names = ['read_file', 'bash', 'read_file', 'apply_edits', 'bash']
    if paged:
        names.append('read_job')
    names.extend(['read_file', 'apply_edits', 'bash', 'bash'])
    require(len(row['actions']) == len(names) and len(row['requests']) == len(names)+1,
            'missing or additional call')
    gates, observed = [], []
    common = dict(arm=arm, policy=row['policy'], initial=row['initial'])
    value = 1
    for turn, (request, note) in enumerate(zip(row['requests'], row['facts'], strict=True)):
        gates.append(dict(kind='dispatch', **common, **request))
        tool_names = ['read_file', 'write_file', 'apply_edits', 'bash', 'read_job']
        if turn >= 3:
            tool_names.append('read_evidence')
        require(0 < request['wire_bytes'] <= 1048576 and request['model'] == turn*2+1 and request['revision'] == revision(value)
                and request['tools'] == tool_names and request['rules'] == row['requests'][0]['rules']
                and all(re.fullmatch('[a-f0-9]{64}', request[k]) for k in ('native', 'sent', 'rules'))
                and request['note'] == (_hash(note) if note else None)
                and (request['native'] == request['sent']) == (note is None), 'request mismatch')
        if turn == len(names):
            break
        name, action = names[turn], row['actions'][turn]
        require(action['name'] == name and action['model'] == request['model']
                and action['request'] == turn*2+2 and action['record'] == (turn+1)*3
                and action['action'] == 1 and action['status'] == ('error' if turn == 4 else 'ok')
                and re.fullmatch('[a-f0-9]{64}', action['output']), 'action mismatch')
        if name == 'read_file':
            params = dict(path='spec' if turn == 0 else 'lib.py', offset=0, length=16000)
        elif name == 'bash':
            cmd = GREP if turn == 1 else REGRESSION if turn == len(names)-1 else check
            params = dict(command=cmd, cwd='.')
            require(action['check'] == ({check: 0, REGRESSION: 1}.get(cmd))
                    and action['forked'] is True and action['exit'] == int(turn == 4)
                    and action['launch_errno'] == action['signal'] == 0
                    and action['timed_out'] is action['cancelled'] is False, 'wrong command result')
        elif name == 'read_job':
            params = dict(job=row['facts'][5]['log']['job'], stream='stdout',
                          offset={'from': 0, 'find': 'AssertionError:'}, limit=96)
        else:
            new = 2 if turn == 3 else expected
            params = dict(path='lib.py', edits=[dict(old_text=SOURCE.format(value),
                                                     new_text=SOURCE.format(new))])
            value = new
            require(action['applied'] is action['durable'] is True
                    and action['cleanup_pending'] is False, 'unconfirmed edit')
        require(action['arguments'] == _hash(params), 'different proposal')
        if name in receipts.REVIEWED:
            vote = {k: action[k] for k in receipts.REVIEW}
            gates.append(dict(kind='review', sent=request['sent'], vote=vote, **common))
            require(action['allowed'] is True and action['signature'] == _hash([name, params])
                    and action['before'] == request['revision'] and action['after'] == revision(value),
                    'missing or mismatched approval')
        observed.append({k: action[k] for k in ('request', 'model', 'name', 'status', 'record',
                                                'output', 'arguments')})
        observed[-1]['batch_revision'] = revision(value)
    require(row['gates'] == _hash(gates) and row['observations'] == _hash(observed),
            'missing or mismatched acknowledgement')


def verify(report):
    """Check redacted evidence offline. Never call the peer or a model."""
    require(set(report) == {'fixed', 'feedback'}, 'unexpected control set')
    baseline = report['fixed'][0]
    for arm, row in zip((*FIELDS, 'M'), report['fixed'], strict=True):
        _verify_trial(row, arm, 3, False)
        normalized = []
        for request, note in zip(row['requests'], row['facts'], strict=True):
            size = request['wire_bytes']
            if note is not None:
                suffix = ',"' + FIELDS[arm] + '":' + compact(note)
                size -= len(compact(suffix).encode()) - 2
            normalized.append(dict(request, sent=request['native'], wire_bytes=size, note=None))
        require(dict(row, arm='M', requests=normalized, facts=[None]*len(normalized),
                     gates=baseline['gates']) == baseline,
                'non-candidate difference')
    for expected, row in zip((3, 4), report['feedback'], strict=True):
        _verify_trial(row, 'C55', expected, True)


if __name__ == '__main__':
    report = control(Path(sys.argv[1]))
    verify(report)
    print(json.dumps(report, separators=(',', ':')))
