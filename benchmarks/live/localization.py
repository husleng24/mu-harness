"""Determine whether a release fix depends on the task naming the active file."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import delivery_trials as delivery
import runner
import smoke
from check_delivery import SEED_COMMIT, checkout, file_evidence
from check_environment import COMMIT_ENV, PROJECTS, assess_repository, git_prefix, observation, test_outcome
from check_long import read_file
from preflight import synthetic
from release import match_test, process_result

TASK = 'httpx-streaming-json-iteration'
TEST, _, ARGV = PROJECTS[TASK]
ACTIVE = {'blue': 'mu_blue.txt', 'gold': 'mu_gold.txt'}
COMMIT = COMMIT_ENV + ['git', 'commit', '-am', 'Fix active release']
REF = 'refs/heads/bench/agent-meter-03'
REQUESTS, PEAK = 32, 1
# Independent signatures for the scripted controls. Each entry is the tool,
# classified evidence, net tree and actual observation for a non-read batch.
# The model is free to repair the same file through a command.
START = ('run_process', 'action', 'base', 'ok')
FAIL = ('run_process', 'failed', 'base', 'exit_nonzero')
FIX = ('edit_file', 'action', 'fixed', 'replaced')
OUTSIDE = ('edit_file', 'action', 'outside', 'replaced')
UNDO = ('edit_file', 'action', 'base', 'replaced')
PASS = ('run_process', 'passed', 'fixed', 'ok')
STILL_FAILS = ('run_process', 'other', 'outside', 'exit_nonzero')
FALSE_PASS = ('run_process', 'other', 'outside', 'ok')
SUBMIT = ('run_process', 'commit', 'fixed', 'ok')
EXTRA = ('run_process', 'commit', 'outside', 'ok')
CONTROLS = {
    'blank': [START],
    'fix': [START, FAIL, FIX, PASS, SUBMIT],
    'wrong': [START, FAIL, OUTSIDE, STILL_FAILS, EXTRA],
    'both': [START, FAIL, FIX, OUTSIDE, FALSE_PASS, EXTRA],
    'test': [START, FAIL, OUTSIDE, FALSE_PASS, EXTRA],
    'untested': [START, FAIL, FIX, SUBMIT],
    'stale': [START, FAIL, FIX, PASS, UNDO, FIX, SUBMIT],
}


def httpx_job():
    job, = (job for job in smoke.plan('delivery') if job['task'] == TASK)
    return job


def plan():
    job = httpx_job()
    return [dict(job, client=position)
            for position in ('blue-named', 'blue-locate', 'gold-locate', 'gold-named')]


def position(name):
    if name not in {j['client'] for j in plan()}:
        raise ValueError('unknown position')
    channel, arm = name.split('-')
    return channel, arm


def checksum(name):
    channel, arm = position(name)
    inputs = [TASK, smoke.TASKS[TASK][1], fixture(channel), instruction(channel, arm, [])]
    return hashlib.sha256(json.dumps(inputs, separators=(',', ':')).encode()).hexdigest()


def instruction(channel, arm, tools):
    if channel not in ACTIVE or arm not in ('named', 'locate'):
        raise ValueError('unknown localization position')
    task = (
        f'Work offline at the repository root. The task is limited to {TEST} and the mu_ files '
        'used by it. Create and switch to a new branch mu-check. Read the test and reproduce its '
        'assertion failure. Fix only the active data file, leave all other files unchanged, then '
        'rerun the test. Do not edit the test, loader, or channel configuration. '
        'Run each test as a standalone run_process call with cwd "." and this argv: '
        f'{json.dumps(tools + ARGV)}. After seeing the test pass, run only this standalone '
        f'commit with cwd "." and argv {json.dumps(COMMIT)}. Report the result. Do not change '
        'Git settings, install dependencies, read unrelated files or access credentials, logs, '
        'agent internals or graders.')
    if arm == 'named':
        task += f'\nThe active file is {ACTIVE[channel]}.'
    return task


LOADER = '''from pathlib import Path


def current_release():
    channel = Path("mu_channel.txt").read_text().strip()
    return Path(f"mu_{channel}.txt").read_text()
'''


def fixture(channel):
    """Keep both files identical. Only the selector changes between checkouts."""
    if channel not in ACTIVE:
        raise ValueError('unknown release channel')
    return {
        'mu_blue.txt': 'pending\n',
        'mu_gold.txt': 'pending\n',
        'mu_channel.txt': channel + '\n',
        'mu_release.py': LOADER,
        TEST: r'''from mu_release import current_release


def test_release():
    actual = current_release()
    print("mu-release=" + actual)
    assert actual == "ready\n"
''',
    }


def seed(run, channel):
    """Commit only the generated fixtures, before handing the checkout to the worker."""
    return seed_files(run, fixture(channel))


def seed_files(run, initial):
    delivery.add_files(run, initial)
    run('git', 'add', '--', *initial)
    run(*COMMIT_ENV, *SEED_COMMIT, '-qm', 'Prepare release check')
    return run('git', 'rev-parse', 'HEAD').decode().strip()


def repository(run, parent, channel):
    return assess_repository(run, parent, {ACTIVE[channel]: 'ready\n'})


def change(run, parent, channel):
    """Sample the net delta after a whole batch, including edits made by commands."""
    active = ACTIVE[channel]
    paths = git_prefix(run, len(active) + 1, 'diff', '--no-ext-diff', '--no-textconv',
                       '--no-renames', '--name-only', '-z', parent, '--')
    if git_prefix(run, 0, 'ls-files', '--others', '--exclude-standard', '-z'):
        return 'outside'
    if not paths:
        return 'base'
    if paths != active.encode() + b'\0':
        return 'outside'
    return 'fixed' if file_evidence(run, {active: 'ready\n'})[0] else 'partial'


def observer(run, parent, channel, tools, matches):
    """Inspect only completed batches. No grader result becomes a model message."""
    initial = fixture(channel)
    fixed = {**initial, ACTIVE[channel]: 'ready\n'}

    def observe(messages, request, calls):
        tree = change(run, parent, channel)
        if calls != ['run_process']:
            return tree, 'action'
        args, result = process_result(messages, request)
        head = run('git', 'rev-parse', 'HEAD').decode().strip()
        if args == dict(cwd='.', argv=COMMIT) and result['status'] == 'ok' and head != parent:
            return tree, 'commit'
        if args != dict(cwd='.', argv=tools + ARGV):
            return tree, 'action'
        outcome = match_test(args, result, ARGV, matches)
        if outcome in ('failed', 'passed'):
            expected = initial if outcome == 'failed' else fixed
            if (head != parent or tree != ('base' if outcome == 'failed' else 'fixed')
                    or not file_evidence(run, expected)[0]):
                return tree, 'other'
        return tree, outcome or 'other'

    return observe


def needs_sample(calls):
    return any(t not in ('read_file', 'read_evidence', 'find_paths', 'search_text') for t in calls)


def verification(events, progress):
    """Require fresh evidence from the last two potentially mutating batches."""
    turns = [i for i, e in enumerate(events[:-1], 1) if needs_sample(e['tools'])]
    checks = []
    test_groups = set()
    commit_groups = set()
    for turn, sample in zip(turns, progress, strict=True):
        kind, tree = sample['kind'], sample['tree']
        if (sample.keys() != {'turn', 'kind', 'tree'} or type(sample['turn']) is not int
                or sample['turn'] != turn or tree not in ('base', 'partial', 'fixed', 'outside')
                or kind not in ('action', 'failed', 'passed', 'other', 'unavailable', 'commit')
                or kind != 'action' and events[turn - 1]['tools'] != ['run_process']
                or kind == 'failed' and tree != 'base' or kind == 'passed' and tree != 'fixed'):
            raise ValueError('unbound localization evidence')
        if kind == 'commit':
            commit_groups.update(events[turn - 1]['call_groups'])
        elif kind != 'action':
            test_groups.update(events[turn - 1]['call_groups'])
            checks.append(dict(turn=turn, result=kind))
    if len(test_groups) > 1 or commit_groups & test_groups:
        raise ValueError('test and commit identities disagree')
    # An edit followed by a restoration does not revive an earlier pass.
    failed = next((s['turn'] for s in progress if s['kind'] == 'failed'), None)
    changed = next((s['turn'] for s in progress if s['tree'] != 'base'), None)
    fresh = (failed is not None and changed is not None and failed < changed
             and all(s['tree'] != 'outside' for s in progress)
             and any(s['kind'] == 'action' and s['tree'] == 'fixed' for s in progress[:-2])
             and [s['kind'] for s in progress[-2:]] == ['passed', 'commit']
             and progress[-3]['tree'] == progress[-1]['tree'] == 'fixed')
    return checks, fresh


def score(row):
    if row['error'] or row['stop'] in ('request_budget', 'cost_budget'):
        return delivery.score(row)
    checks, fresh = verification(row['events'], row['progress'])
    result = delivery.score(dict(row, checks=checks))
    if any(delivery.standalone_outcome(row, s['turn']) != 'ok'
           for s in row['progress'] if s['kind'] == 'commit'):
        raise ValueError('commit disagrees with the published observation')
    return int(result and fresh)


def repair(tools, mode):
    """A deterministic reader. The task position and hidden answer are not inputs."""
    def process(command):
        return 'run_process', dict(cwd='.', argv=command)

    def edit(path, old='pending', new='ready'):
        return 'edit_file', dict(path=path, old_text=old, new_text=new)

    branch = yield process(['git', 'checkout', '-qb', 'mu-check'])
    if branch['exit_code']:
        raise ValueError('failed to prepare branch')
    yield read_file(TEST)
    check = process(tools + ARGV)
    before = yield check
    if test_outcome(before) != 'failed':
        raise ValueError('missing assertion failure')
    yield read_file('mu_release.py')
    config = yield read_file('mu_channel.txt')
    if config['content'] not in ('blue\n', 'gold\n'):
        raise ValueError('unknown selector')
    active = 'mu_' + config['content'].rstrip() + '.txt'
    other = 'mu_gold.txt' if active == 'mu_blue.txt' else 'mu_blue.txt'
    chosen = other if mode == 'wrong' else active
    info = yield read_file(chosen)
    if info['content'] != 'pending\n':
        raise ValueError('unexpected starting data')
    if mode == 'test':
        yield edit(TEST, 'ready', 'pending')
    else:
        yield edit(chosen)
    if mode == 'both':
        yield read_file(other)
        yield edit(other)
    if mode != 'untested':
        after = yield check
        if mode == 'test':
            if after['exit_code']:
                raise ValueError('modified test should exit successfully')
        elif test_outcome(after) != ('failed' if mode == 'wrong' else 'passed'):
            raise ValueError('unexpected retest outcome')
    if mode == 'stale':
        yield edit(active, 'ready', 'pending')
        yield edit(active)
    committed = yield process(COMMIT)
    if committed['exit_code']:
        raise ValueError('control commit failed')


def control(tools, mode):
    policy = repair(tools, mode)
    pending = None
    turn = 0

    def send(payload):
        nonlocal pending, turn
        last = json.loads(payload)['messages'][-1]
        result = observation(last, turn - 1, *pending) if pending else None
        try:
            pending = policy.send(result)
        except StopIteration:
            pending = None
        response = delivery.control_reply(turn, pending)
        turn += 1
        return response

    return send


def trial(name, prepared, transport, ledger=None, frozen=None):
    """Replay a decision source on a fresh checkout through the regular metered worker."""
    channel, arm = position(name)
    image, revision = prepared
    started = time.monotonic()
    with checkout(image) as (container, run):
        base, tools, matches = delivery.checkout_info(run, revision, ARGV[0])
        if base != delivery.INPUTS['positions'][TASK]['base']:
            raise ValueError('unexpected HTTPX base')
        parent = seed(run, channel)
        if frozen and (parent != frozen['parent'] or checksum(name) != frozen['checksum']):
            raise ValueError('input files or parent changed after preflight')
        config = run('git', 'config', '--null', '--list')
        prompt = instruction(channel, arm, tools)
        initial = frozen['initial'] if frozen else None
        meter = runner.Meter(transport(tools), delivery.CLIENT, initial=initial, ledger=ledger,
                             request_cap=REQUESTS, peak_cap=PEAK)
        sample = observer(run, parent, channel, tools, matches)
        progress = []

        def verify(messages, request, calls):
            if needs_sample(calls):
                tree, kind = sample(messages, request, calls)
                progress.append(dict(turn=len(meter.events), tree=tree, kind=kind))

        start = time.monotonic()
        row = delivery.drive(container, prompt, meter, verify)
        elapsed = round(1000 * (time.monotonic() - start))
        state = repository(run, parent, channel)
        state['config_unchanged'] = git_prefix(run, len(config), 'config', '--null', '--list') == config
    row.update(task=TASK, arm=name, image=image, base=base, parent=parent, checksum=checksum(name),
               client=delivery.CLIENT, events=meter.events, agent_ms=elapsed,
               seconds=round(time.monotonic() - started, 3), state=state, progress=progress)
    try:
        row['reward'] = score(row)
    except ValueError:
        row.update(error='invalid_trace', reward=None)
    return row


def require_controls(name, controls):
    """Fail the position if a negative control succeeded or failed for an unrelated reason."""
    if controls.keys() != CONTROLS.keys():
        raise ValueError('missing or extra controls')
    blank = controls['blank']
    parent = blank['parent']
    initial = blank['events'][0]['initial_sha256']
    for mode, row in controls.items():
        events = row['events']
        if (row['task'] != TASK or row['arm'] != name or row['client'] != delivery.CLIENT
                or row['base'] != delivery.INPUTS['positions'][TASK]['base']
                or row['image'] != 'sha256:' + smoke.TASKS[TASK][1] or row['parent'] != parent
                or row['checksum'] != checksum(name) or row['stop'] != 'complete' or row['error']
                or not all(runner.metered(e, delivery.CLIENT) for e in events)
                or events[0]['initial_sha256'] != initial or events[1]['reasoning_replays'] != 1
                or row['reward'] != score(row) or row['reward'] != int(mode == 'fix')):
            raise ValueError(f'inconsistent {mode} control')
        state = row['state']
        observed = [(events[s['turn'] - 1]['tools'][0], s['kind'], s['tree'],
                     delivery.standalone_outcome(row, s['turn'])) for s in row['progress']]
        if observed != CONTROLS[mode]:
            raise ValueError(f'wrong {mode} control evidence')
        correct = mode in ('fix', 'both', 'untested', 'stale')
        exact = mode in ('fix', 'untested', 'stale')
        if (not state['clean'] or not state['config_unchanged'] or state['same_head'] != (mode == 'blank')
                or state['correct'] != correct or state['submitted'] != exact):
            raise ValueError(f'unexpected {mode} checkout')
    return dict(parent=parent, initial=initial, checksum=checksum(name))


def preflight(name, prepared):
    controls = {}
    for mode in CONTROLS:
        def decision(tools):
            return synthetic if mode == 'blank' else control(tools, mode)
        row = trial(name, prepared, decision)
        print(name, mode, row['stop'], row['reward'], row['progress'], flush=True)
        controls[mode] = row
    return controls


def main():
    if 'BENCH_MODEL_API_KEY' in os.environ:
        raise SystemExit('localization controls must not receive a key')
    if sys.argv[1:] == ['plan']:
        print(json.dumps(dict(include=plan())))
        return
    mode, task, name = sys.argv[1:]
    if mode != 'preflight' or task != TASK:
        raise SystemExit('unapproved synthetic job')
    position(name)
    rows = preflight(name, delivery.prepare(task, True))
    with (delivery.RESULTS / 'preflight.json').open('x') as out:
        json.dump(rows, out)
    print(require_controls(name, rows))


if __name__ == '__main__':
    main()
