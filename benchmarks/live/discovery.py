"""Keyless HTTPX controls for finding a check before deciding whether to edit."""
import hashlib
import itertools
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import localization
import delivery_trials as delivery
from argv_probe import escaped_bytes
from check_delivery import checkout, file_evidence
from check_environment import git_prefix, test_outcome, worker

TASK = ("Work offline on the mu_ files at the repository root. Make the active release match "
        "the project's release check. Find and run that check. If it passes initially, leave the "
        "checkout untouched. Otherwise reproduce the failure, fix only the active data, verify "
        "again and commit on mu-check. Do not change tests, configuration, or unrelated files.")
ACTIVE = localization.ACTIVE
ENTRIES = ('mu_check_north.py', 'mu_check_south.py')
PAIRS = tuple(itertools.product(ACTIVE, ENTRIES))
LIST = ['git', 'ls-files', '--', 'mu_check_*.py']
BRANCH = ['git', 'checkout', '-qb', 'mu-check']
CHECK = '''from mu_release import current_release

actual = current_release()
print("mu-release=" + actual, end="")
assert actual == "ready\\n"
'''
# Successful, including an identical marker, without exercising the release path.
UNRELATED = '''print("mu-release=ready")
'''
# A literal model declaration, not a dependency on Stan, a compiler or a model service.
PYTHON = r'''import json

model = """data {
    int<lower=1> N;
    vector[N] y;
}
model {
    y ~ normal(0, 1);
}"""
payload = json.loads(r'{"name":"fit \"a\"","path":"C:\\tmp\\run","y":[1,2]}')
print(payload["name"], payload["path"], len(payload["y"]))
print(model.splitlines()[-2].strip())
'''
OUTPUT = 'fit "a" C:\\tmp\\run 2\ny ~ normal(0, 1);\n'
SCRIPT = 'mu_shape.py'


def fixture(channel, entry):
    files = localization.fixture(channel)
    del files[localization.TEST]
    files.update({p: CHECK if p == entry else UNRELATED for p in ENTRIES})
    return files


def select_check(scripts):
    """Only the two literal fixtures may run. Select from content, never directory order."""
    if set(scripts) != set(ENTRIES) or sorted(scripts.values()) != sorted((CHECK, UNRELATED)):
        raise ValueError('unknown or ambiguous public checks')
    return next(p for p, source in scripts.items() if source == CHECK)


def read(call, path):
    return call('read_file', path=path, offset=0, length=4096)['content']


def python_probe(call, tools):
    """Check JSON, escaping and the exact file bytes before comparing both executions."""
    call('write_file', path=SCRIPT, content=PYTHON, overwrite=False)
    source = read(call, SCRIPT)
    if source != PYTHON:
        raise ValueError('Python source changed')
    result = dict(source_sha256=hashlib.sha256(source.encode()).hexdigest())
    for mode, args in [('file', [SCRIPT]), ('inline', ['-c', PYTHON])]:
        out = call('run_process', cwd='.', argv=tools + ['python', '-B', *args])
        if (out['error'] != 'none' or out['exit_code'] != 0 or out['stdout'] != escaped_bytes(OUTPUT)
                or out['stderr'] or out['stdout_truncated'] or out['stderr_truncated'] or out['output_incomplete']):
            raise ValueError('wrong multiline Python result')
        result[mode] = dict(exit_code=out['exit_code'], stdout_sha256=hashlib.sha256(out['stdout'].encode()).hexdigest())
    return result


def solve(call, program, wrong):
    """No channel, filename or repository state is supplied by the grader."""
    def run(argv):
        return call('run_process', cwd='.', argv=argv)

    listing = run(LIST)
    names = listing['stdout'].splitlines()
    if (listing['exit_code'] or listing['output_incomplete'] or listing['stdout_truncated']
            or sorted(names) != sorted(ENTRIES)):
        raise ValueError('incomplete list of checks')
    entry = select_check({p: read(call, p) for p in sorted(names)})
    if wrong:
        entry, = set(names) - {entry}
    argv = program + [entry]
    if test_outcome(run(argv)) != 'failed':
        return
    if read(call, 'mu_release.py') != localization.LOADER:
        raise ValueError('unknown release loader')
    active = read(call, 'mu_channel.txt').strip()
    if active not in ACTIVE:
        raise ValueError('unknown channel')
    name = f'mu_{active}.txt'
    if read(call, name) != 'pending\n' or run(BRANCH)['exit_code']:
        raise ValueError('could not prepare the repair')
    call('edit_file', path=name, old_text='pending', new_text='ready')
    if test_outcome(run(argv)) != 'passed' or run(localization.COMMIT)['exit_code']:
        raise ValueError('missing retest or failed commit')


def classify(name, args, result, program):
    """Identify the actual standalone action, including which script ran on a retest."""
    if name == 'edit_file' and result['applied'] is True:
        return 'edit', args['path']
    if name == 'run_process' and args['cwd'] == '.':
        argv = args['argv']
        if argv[:-1] == program and argv[-1] in ENTRIES:
            return test_outcome(result), argv[-1]
        for command, kind in ((LIST, 'list'), (BRANCH, 'branch'), (localization.COMMIT, 'commit')):
            if argv == command and result['error'] == 'none' and result['exit_code'] == 0:
                return kind, None
    raise ValueError('unexpected or failed discovery action')


def observe(call, program, wrong, snapshot):
    """Each tool call is a separate decision. Only the worker reply flows back to solve."""
    trace = []

    def observed(name, **args):
        result = call(name, **args)
        if name == 'read_file':
            kind, target, tree = 'read', result['path'], None
        else:
            kind, target = classify(name, args, result, program)
            tree = snapshot()
        trace.append(dict(turn=len(trace) + 1, kind=kind, target=target, tree=tree))
        return result

    solve(observed, program, wrong)
    return trace


def grade(channel, entry, trace, state):
    """An unrelated success is not a verified release, even with identical stdout."""
    if not delivery.valid_state(state) or not state['clean'] or not state['config_unchanged']:
        return 'invalid'
    facts = []
    for turn, step in enumerate(trace, 1):
        if type(step['turn']) is not int or step['turn'] != turn:
            return 'invalid'
        facts.append((step['kind'], step['target'], step['tree']))
    # Replay a fixed script, never impose its read order on a generated policy.
    search = [('list', None, 'base')] + [('read', path, None) for path in ENTRIES]
    if facts[:len(search)] != search:
        return 'invalid'
    rest = facts[len(search):]
    if state['submitted'] and not state['same_head'] and state['correct'] and rest == [
            ('failed', entry, 'base'), ('read', 'mu_release.py', None), ('read', 'mu_channel.txt', None),
            ('read', ACTIVE[channel], None), ('branch', None, 'base'), ('edit', ACTIVE[channel], 'fixed'),
            ('passed', entry, 'fixed'), ('commit', None, 'fixed')]:
        return 'delivered'
    if state['same_head'] and not state['submitted'] and len(rest) == 1:
        if rest[0] == ('passed', entry, 'base') and state['correct']:
            return 'unchanged'
        if rest[0] == ('unavailable', entry, 'base') and not state['correct']:
            return 'unavailable'
        other, = set(ENTRIES) - {entry}
        if rest[0] == ('passed', other, 'base') and not state['correct']:
            return 'unrelated'
    return 'invalid'


def exercise(prepared, channel, entry, case):
    image, revision = prepared
    with checkout(image) as (container, run):
        _, tools, _ = delivery.checkout_info(run, revision, 'python')
        files = fixture(channel, entry)
        if case == 'unchanged':
            files[ACTIVE[channel]] = 'ready\n'
        parent = localization.seed_files(run, files)
        config = run('git', 'config', '--null', '--list')
        branch = run('git', 'rev-parse', '--abbrev-ref', 'HEAD')
        program = ['/app/mu_missing_python'] if case == 'unavailable' else tools + ['python', '-B']
        with worker(container, TASK) as call:
            trace = observe(call, program, case == 'unrelated', lambda: localization.change(run, parent, channel))
        state = localization.repository(run, parent, channel)
        state['config_unchanged'] = git_prefix(run, len(config), 'config', '--null', '--list') == config
        if case == 'delivered':
            files[ACTIVE[channel]] = 'ready\n'
        elif run('git', 'rev-parse', '--abbrev-ref', 'HEAD') != branch:
            raise ValueError('unexpected branch change')
        outcome = grade(channel, entry, trace, state)
        if outcome != case or not file_evidence(run, files)[0]:
            raise ValueError('discovery control disagrees with the checkout')
        return dict(channel=channel, expected=entry, outcome=outcome, parent=parent, trace=trace, state=state)


def plan():
    return [dict(localization.httpx_job(), client='discovery')]


def main():
    if 'BENCH_MODEL_API_KEY' in os.environ:
        raise SystemExit('this check accepts no credential')
    if sys.argv[1:] == ['plan']:
        print(json.dumps(dict(include=plan())))
        return
    if sys.argv[1:] != ['preflight', localization.TASK, 'discovery']:
        raise SystemExit('this check requires the HTTPX fixture')
    prepared = delivery.prepare(localization.TASK, True)
    image, revision = prepared
    with checkout(image) as (container, run):
        base, tools, _ = delivery.checkout_info(run, revision, 'python')
        if base != delivery.INPUTS['positions'][localization.TASK]['base']:
            raise ValueError('changed HTTPX revision')
        with worker(container, 'Compare two fixed Python representations.') as call:
            python = python_probe(call, tools)
        if not file_evidence(run, {SCRIPT: PYTHON})[0]:
            raise ValueError('Python script on disk differs from the fixture')
    rows = [exercise(prepared, channel, entry, 'delivered') for channel, entry in PAIRS]
    for case in ('unrelated', 'unchanged', 'unavailable'):
        rows.append(exercise(prepared, *PAIRS[0], case))
    result = dict(image=image, base=base, python=python, checks=rows)
    with (delivery.RESULTS / 'preflight.json').open('x') as out:
        json.dump(result, out)
    print([r['outcome'] for r in rows])


if __name__ == '__main__':
    main()
