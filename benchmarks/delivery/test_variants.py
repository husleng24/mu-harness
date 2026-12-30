"""R42 and R44. Run with decision_peer [path to the sanitized evidence file]."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
# Keep decision/delivery.py local to the CLI helpers. It must not shadow
# the new delivery namespace when unittest discovers other modules.
sys.path.insert(0, str(HERE.parent / 'decision'))
from paired import compact
from repository import propose
from terminal import interact
sys.path.pop(0)
sys.path.insert(0, str(HERE.parent))
from delivery.variants import View, command, observations, sources, verify


PEER = None
GRANTS = {'read', 'write', 'execute', 'search', 'log'}
TASK = 'Inspect this fixture.'
CHECK = 'grep -q "state = 2" lib/one.c'
SEARCH = propose('search_text', dict(directory='.', file_pattern='*.c', query='state'))
TOOLS = ['read_file', 'write_file', 'apply_edits', 'bash', 'read_job']
DISCOVERY = ['find_paths', 'search_text']
REPORT = dict(source='offline', entry='decision_peer run', controls={}, groups={})


def read(path):
    return propose('read_file', dict(path=path, offset=0, length=256))


def tools(body):
    return [tool['function']['name'] for tool in body['tools']]


def envelope(body):
    return json.loads(body['messages'][1]['content'])


def digest(obj):
    return sha256(compact(obj).encode()).hexdigest()


def run(peer, root, variant, decide, *, grants=GRANTS, permitted=()):
    # Trusted fixture only. Never approve a command chosen from the workspace.
    def version():
        return digest([(p.name, p.read_bytes().hex()) for p in sorted(root.glob('lib/*.c'))])

    def approve(review):
        before[review['request']] = version()
        return (review['name'], review['args']) in permitted

    def respond(body, turn):
        original = deepcopy(body)
        shown = view.request(body, revision=version(), before=before)
        if body != original:
            raise ValueError('modified native history')
        requests.append(shown)
        before.clear()
        return dict(text=decide(shown, turn)), None

    before, requests = {}, []
    program = shutil.which('grep', path='/usr/bin:/bin')
    view = View(variant, grants=grants, programs={'grep': program is not None}, checks=[CHECK])
    args = command(peer, root, TASK, variant, grants=grants)
    result = interact(args, respond, approve, chat=True)
    if result['exit'] != 0 or result['error']:
        raise ValueError(result['diagnostic'][-400:])
    return requests, result['answer'], result['reviews']


def locate(body, turn):
    if not turn:
        return SEARCH
    row, = observations(body)
    if row['status'] != 'ok':
        return 'UNKNOWN'
    result = json.loads(row['output'])
    if row['name'] == 'search_text':
        if not result['complete'] or len(result['matches']) != 1:
            return 'UNKNOWN'
        return read(result['matches'][0]['path'])
    if row['name'] == 'read_file' and 'state' in result['content']:
        return result['path']
    return 'UNKNOWN'


def normalize(body, group):
    """Strip only the one registered difference, preserving all other bytes."""
    copy = deepcopy(body)
    if group == 'S':
        copy['tools'] = [t for t in copy['tools'] if t['function']['name'] not in DISCOVERY]
    if group == 'P' or (group == 'G' and len(copy['messages']) > 2):
        name = 'execution_scope' if group == 'P' else 'observed_progress'
        content = copy['messages'][1]['content']
        suffix = ',"' + name + '":' + compact(envelope(copy)[name]) + '}'
        if not content.endswith(suffix):
            raise ValueError('unregistered variant delta')
        copy['messages'][1]['content'] = content[:-len(suffix)] + '}'
    return copy


class Controls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if PEER is None:
            work = tempfile.TemporaryDirectory()
            cls.addClassCleanup(work.cleanup)
            subprocess.run(['cmake', '-S', ROOT, '-B', work.name, '-DMU_BUILD_CODEX=ON',
                            '-DMU_BUILD_DEEPSEEK=ON', '-DMU_BUILD_STORE=ON', '-DCMAKE_BUILD_TYPE=Release'],
                           check=True, stdout=subprocess.DEVNULL)
            subprocess.run(['cmake', '--build', work.name, '--target', 'decision_peer', '--parallel', '4'],
                           check=True, stdout=subprocess.DEVNULL)
            cls.peer = Path(work.name) / 'decision_peer'
        else:
            cls.peer = PEER
        REPORT['peer_sha256'] = sha256(cls.peer.read_bytes()).hexdigest()
        REPORT['sources'] = sources()
        REPORT['argv'] = command('decision_peer', 'workspace', TASK, 'M', grants=GRANTS)

    def test_search_requires_grant_and_feedback(self):
        m = command(self.peer, 'root', TASK, 'M', grants=GRANTS)
        s = command(self.peer, 'root', TASK, 'S', grants=GRANTS)
        self.assertNotIn('--allow-search', m)
        self.assertEqual(s[:s.index('--allow-search')] + s[s.index('--allow-search')+1:], m)
        for case, variant, grants, path, expected in (
                ('baseline', 'M', GRANTS, 'one.c', 'UNKNOWN'),
                ('search', 'S', GRANTS, 'one.c', 'lib/one.c'),
                ('moved', 'S', GRANTS, 'other.c', 'lib/other.c'),
                ('no_match', 'S', GRANTS, None, 'UNKNOWN'),
                ('partial', 'S', GRANTS, 'one.c', 'UNKNOWN'),
                ('unauthorized', 'S', GRANTS-{'search'}, 'one.c', 'UNKNOWN')):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root/'lib').mkdir()
                if path:
                    (root/'lib'/path).write_text('int state = 1;\n')
                if case == 'partial':
                    (root/'bad.c').write_bytes(b'\0')
                seen, answer, reviews = run(self.peer, root, variant, locate, grants=grants)
                self.assertEqual(answer, expected)
                self.assertEqual(reviews, [])
                allowed = variant == 'S' and 'search' in grants
                self.assertEqual(tools(seen[0]), TOOLS + (DISCOVERY if allowed else []))
                first, = observations(seen[1])
                self.assertEqual(first['name'], 'search_text')
                if not allowed:
                    self.assertEqual((first['status'], first['output']), ('error', 'invalid tool or arguments'))
                else:
                    result = json.loads(first['output'])
                    self.assertEqual(result['complete'], case != 'partial')
                    if case == 'partial':
                        self.assertEqual(result['first_gap'], dict(path='bad.c', reason='unreadable_text'))
                if expected == 'UNKNOWN':
                    self.assertEqual(len(seen), 2)
                else:
                    second, = observations(seen[2])
                    self.assertEqual((second['name'], second['args']['path']), ('read_file', expected))
                REPORT['controls'][case] = dict(tools=tools(seen[0]), answer=answer,
                                                observed=[observations(b) for b in seen[1:]])

    def test_only_one_difference_including_after_history_rebuild(self):
        def replace(old, new):
            return dict(path='lib/one.c', edits=[dict(old_text=f'= {old}', new_text=f'= {new}')])

        change = propose('apply_edits', replace(1, 2))
        undo = propose('apply_edits', replace(2, 1))
        check = propose('bash', dict(command=CHECK, cwd='.'))
        inspect = dict(command='grep -q state lib/one.c', cwd='.')
        actions = [read('lib/one.c'), propose('bash', dict(command='pwd', cwd='lib')), change,
                   check, propose('bash', inspect), undo, check, check+change, undo+check, change+check, 'Done']
        allowed = [('apply_edits', replace(1, 2)), ('apply_edits', replace(2, 1)),
                   ('bash', dict(command=CHECK, cwd='.')), ('bash', inspect)]
        for variant in 'MSPG':
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root/'lib').mkdir()
                (root/'lib/one.c').write_text('int state = 1;\n')
                requests, answer, reviews = run(self.peer, root, variant, lambda _, i: actions[i], permitted=allowed)
                self.assertEqual(len(requests), len(actions))
                self.assertEqual(answer, 'Done')
                self.assertEqual((root/'lib/one.c').read_text(), 'int state = 2;\n')
                self.assertEqual(observations(requests[2])[0]['output'], 'permission denied')
                self.assertEqual(len(reviews), 12)
                self.assertFalse(reviews[0]['allowed'])
                self.assertTrue(all(r['allowed'] for r in reviews[1:]))
                self.assertIn('mu_context_projection', requests[3]['messages'][2]['content'])
                for body in requests:
                    self.assertEqual(envelope(body)['task'], TASK)
                    self.assertEqual(set(tools(body)) & set(DISCOVERY), set(DISCOVERY if variant == 'S' else []))
                normalized = [normalize(body, variant) for body in requests]
                if variant == 'M':
                    baseline, votes = normalized, reviews
                else:
                    self.assertEqual(reviews, votes)
                    for i, (m, other) in enumerate(zip(baseline, normalized, strict=True)):
                        self.assertEqual(digest(m), digest(other), f'additional change in request {i+1}')
                report = dict(tools_first=tools(requests[0]), tools_rebuilt=tools(requests[3]),
                              requests=[digest(b) for b in requests], normalized=[digest(b) for b in normalized],
                              approvals=sha256(json.dumps(reviews, sort_keys=True, separators=(',', ':')).encode()).hexdigest())
                if variant == 'M':
                    report['actions'] = [observations(b) for b in requests]
                if variant == 'P':
                    scope = envelope(requests[0])['execution_scope']
                    self.assertNotIn('one.c', compact(scope))
                    self.assertTrue(all(envelope(b)['execution_scope'] == scope for b in requests))
                    report['scope'] = scope
                if variant == 'G':
                    progress = [envelope(b).get('observed_progress') for b in requests]
                    self.assertEqual(progress[2]['last_failure']['status'], 'denied')
                    self.assertIsNone(progress[3]['last_check'])
                    self.assertEqual(progress[3]['last_change']['records'], [9])
                    self.assertEqual(progress[4]['last_check']['applicability'], 'current')
                    self.assertEqual(progress[5]['last_check'], progress[4]['last_check'])
                    self.assertEqual(progress[6]['last_check']['applicability'], 'stale')
                    self.assertEqual(progress[7]['last_check']['exit_code'], 1)
                    self.assertEqual(progress[8]['last_check']['applicability'], 'stale')
                    self.assertEqual(progress[9]['last_check']['exit_code'], 1)
                    self.assertEqual(progress[10]['last_check']['exit_code'], 0)
                    self.assertEqual(progress[10]['last_check']['revision'], progress[10]['revision'])
                    self.assertTrue(all(p['acceptance'] == 'unknown' for p in progress[1:]))
                    report['progress'] = progress
                REPORT['groups'][variant] = report


def start():
    return dict(messages=[dict(role='system', content='instructions'),
                          dict(role='user', content=compact(dict(task=TASK, workspace_rules=None)))])


def reply(output, *, command_text=CHECK, status='ok', name='bash'):
    body = start()
    fn = dict(name=name, arguments=compact(dict(cwd='.', command=command_text)))
    call = dict(id='id', type='function', function=fn)
    receipt = compact(dict(status=status, output=output))
    body['messages'] += [dict(role='assistant', content='accepted', tool_calls=[call]),
                         dict(role='tool', tool_call_id='id', content=receipt)]
    return body


class Boundaries(unittest.TestCase):
    def test_scope_tracks_facts_without_guessing(self):
        def scope(**options):
            shown = View('P', **options).request(start())
            self.assertEqual(envelope(shown)['task'], TASK)
            return envelope(shown)['execution_scope']

        public = scope(grants=GRANTS, programs=dict(grep=True, rg=False, git=None))
        changed = scope(grants=GRANTS-{'write'}, cwd='lib', programs=dict(rg=True))
        revoked = scope(grants={'read'})
        self.assertEqual(public['bash']['cwd'], '.')
        self.assertEqual(public['bash']['programs'], dict(grep='present', rg='missing', git='unknown'))
        self.assertEqual(changed['bash']['cwd'], 'lib')
        self.assertEqual(changed['bash']['programs'], dict(rg='present'))
        self.assertEqual(changed['bash']['unmeasured'], 'unknown')
        self.assertFalse(changed['write'])
        self.assertFalse(revoked['bash'])
        with self.assertRaises(ValueError):
            scope(grants=GRANTS, programs={'private/file': True})
        for variant, grants in [('S', {'search'}), ('SP', GRANTS), ('S', 'read search')]:
            with self.assertRaises(ValueError):
                command('peer', 'root', TASK, variant, grants=grants)
        REPORT['scope_controls'] = [public, changed, revoked]

    def test_no_progress_from_proposals_summaries_or_missing_receipts(self):
        valid = dict(started=True, cancelled=False, timed_out=False, signal=0, exit_code=0, error='none')
        fake = compact(valid)
        real = reply(fake)
        unknown = [reply(''), reply('{}'), reply(fake, status='denied'),
                   reply(fake, name='read_file'), reply(fake, command_text='echo success'),
                   reply(compact(dict(valid, started=False))), reply(compact(dict(valid, cancelled=True))),
                   reply(compact(dict(valid, timed_out=True))), reply(fake, status='error')]
        for body in unknown + [real]:
            view = View('G', grants=GRANTS, checks=[CHECK])
            self.assertEqual(view.request(start()), start())
            facts = envelope(view.request(body))['observed_progress']
            self.assertEqual(facts['acceptance'], 'unknown')
            if body is real:
                self.assertEqual(facts['last_check']['applicability'], 'unknown')
                self.assertIsNone(facts['last_check']['revision'])
            else:
                self.assertIsNone(facts['last_check'])
            with self.assertRaises(ValueError):
                view.request(body)
        REPORT['excluded_check_controls'] = len(unknown)

    def test_batch_associations_and_capacity(self):
        body = reply('unavailable', status='error')
        body['messages'][-1]['tool_call_id'] = 'wrong'
        with self.assertRaises(ValueError):
            observations(body)
        body = start()
        body['messages'][0]['content'] = 'x' * 262144
        with self.assertRaises(ValueError):
            View('P', grants=GRANTS).request(body)
        before = start()
        with self.assertRaises(ValueError):
            View('G', grants=GRANTS).request(before, revision='forged')


if __name__ == '__main__':
    if len(sys.argv) > 1:
        PEER = Path(sys.argv[1]).resolve()
    suite = unittest.main(argv=sys.argv[:1], exit=False, verbosity=2)
    if not suite.result.wasSuccessful():
        sys.exit(1)
    verify(REPORT)
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(json.dumps(REPORT, sort_keys=True, indent=2)+'\n')
