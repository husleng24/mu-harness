"""One credential-free control pair and at most one live synthetic task per disposable VM."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import tomllib

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'harbor')]
import long_trials
import report
import runner
import smoke
from check_delivery import checkout, file_evidence
from check_environment import COMMIT_ENV, PROJECTS, RELEASE, assess_repository
from check_long import MODEL, reply
from preflight import synthetic
from release import check_result, delivered, instruction

REF = 'refs/heads/bench/agent-meter-02'
REQUESTS, PEAK = 32, 1
CLIENT = 'mu-checkpoint'
RESULTS = Path('results')


def plan():
    jobs = smoke.plan('delivery')
    if len(jobs) != 3 or set(PROJECTS) != {j['task'] for j in jobs} or set(PROJECTS) != runner.DEEP_SWE.keys():
        raise ValueError('unexpected release fixtures')
    return [dict(job, client=arm) for i, job in enumerate(jobs)
            for arm in (('informed', 'plain') if i % 2 else ('plain', 'informed'))]


def checksum(task):
    project = PROJECTS[task]
    fixture = [task, smoke.TASKS[task][1], project, RELEASE, 'pending\n', instruction(project, [])]
    return hashlib.sha256(json.dumps(fixture, separators=(',', ':')).encode()).hexdigest()


def prepare(task, pull):
    # Check out only the image descriptor. No upstream instructions, solutions or grader.
    path = Path('upstream/tasks', task, 'task.toml')
    if subprocess.check_output(['git', '-C', 'upstream', 'rev-parse', 'HEAD'], text=True).strip() != smoke.DEEP[1]:
        raise ValueError('wrong descriptor revision')
    descriptor = tomllib.loads(path.read_text())
    tag = descriptor['environment']['docker_image']
    if pull:
        smoke.pull_image(tag)
    image = 'sha256:' + smoke.TASKS[task][1]
    actual = subprocess.check_output(['docker', 'image', 'inspect', '--format', '{{.Id}}', tag], text=True)
    if actual.strip() != image:
        raise ValueError('changed project image')
    return image, descriptor['metadata']['base_commit_hash']


def seed(run, revision, project):
    base = run('git', 'rev-parse', 'HEAD').decode().strip()
    if (not re.fullmatch('[0-9a-f]{40}', base)
            or run('git', 'rev-parse', '--verify', '--end-of-options', revision + '^{commit}') != (base + '\n').encode()
            or run('git', 'status', '--porcelain=v1', '-z', '--untracked-files=all')):
        raise ValueError('wrong parent or dirty checkout')
    search, home = run('/bin/sh', '-ec', 'printf "%s\\n" "$PATH" "$HOME"').decode().splitlines()
    if not home.startswith('/') or not search:
        raise ValueError('missing image defaults')
    test, source, _ = project
    for name, contents in [(test, source), (RELEASE, 'pending\n')]:
        run('sh', '-ec', 'test ! -e "$1" && test ! -L "$1" && cat > "$1"', 'seed', name, data=contents.encode())
    return base, ['env', 'PATH=' + search, 'HOME=' + home]


def control(project, tools):
    """Exercise the real tool path and both test outcomes without any service calls."""
    test, _, argv = project

    def process(command):
        return 'run_process', dict(cwd='.', argv=command)

    check = process(tools + argv)
    actions = [process(['git', 'checkout', '-qb', 'mu-check']), check,
               ('edit_file', dict(path=RELEASE, old_text='pending', new_text='ready')), check,
               process(['git', 'add', '--', test, RELEASE]),
               process(COMMIT_ENV + ['git', 'commit', '-qm', 'Verify release']), None]

    def send(payload):
        messages = json.loads(payload)['messages']
        turn = sum(m['role'] == 'tool' for m in messages)
        if turn in (2, 4):
            if check_result(messages, 2 * turn - 1, argv) != ('failed' if turn == 2 else 'passed'):
                raise ValueError('missing expected fixture feedback')
        elif turn and json.loads(messages[-1]['content'])['status'] != 'ok':
            raise ValueError('failed fixture setup or commit')
        body = json.loads(reply(turn, actions[turn]))
        body['choices'][0]['message']['reasoning_content'] = 'Check the result.'
        body.update(model='deepseek-flash', usage=dict(prompt_tokens=10, completion_tokens=5,
                    prompt_cache_hit_tokens=0, prompt_cache_miss_tokens=10, total_tokens=15))
        return 200, json.dumps(body).encode()

    return send


def drive(container, prompt, meter, verify):
    command = ['docker', 'exec', '-i', container, '/tmp/worker', '--isolated-harbor',
               MODEL, runner.LONG[CLIENT], prompt]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            request = 1
            while True:
                line = child.stdout.readline(runner.LIMIT + 1)
                if not line.endswith(b'\n'):
                    raise ValueError('missing or oversized worker packet')
                packet = json.loads(line)
                if 'dispatches' in packet:
                    if child.wait(timeout=10) != int(runner.mu_stop(packet) != 'complete'):
                        raise ValueError('inconsistent worker exit')
                    return dict(packet, stop=runner.mu_stop(packet), error=None)
                if meter.events:
                    calls = meter.events[-1]['tools']
                    if calls == ['run_process']:
                        verify(packet['messages'], request)
                    request += 1 + len(calls)
                response = meter.request(packet)
                if response is None:
                    # No new response or action after the transport closes.
                    stop = 'request_budget' if meter.stop == 'budget' else meter.stop
                    return dict(stop=stop, error=None if stop in ('cost_budget', 'request_budget') else stop)
                child.stdin.write(response + b'\n')
                child.stdin.flush()
        finally:
            if child.poll() is None:
                child.kill()


def trial(task, arm, prepared, send, ledger=None, initial=None):
    image, revision = prepared
    project = PROJECTS[task]
    test, source, argv = project
    started = time.monotonic()
    with checkout(image) as (container, run):
        base, tools = seed(run, revision, project)
        config = run('git', 'config', '--null', '--list')
        prompt = instruction(project, tools if arm == 'informed' else [])
        if send is control:
            send = control(project, tools)
        meter = runner.Meter(send, CLIENT, initial=initial, ledger=ledger, request_cap=REQUESTS, peak_cap=PEAK)
        checks = []

        def verify(messages, request):
            outcome = check_result(messages, request, argv)
            if outcome is None:
                return
            # A real test must have run on the expected inputs before committing.
            if outcome in ('failed', 'passed'):
                contents = 'pending\n' if outcome == 'failed' else 'ready\n'
                if (run('git', 'rev-parse', 'HEAD').decode().strip() != base
                        or not file_evidence(run, {test: source, RELEASE: contents})[0]):
                    outcome = 'other'
            checks.append(dict(turn=len(meter.events), result=outcome))

        start = time.monotonic()
        row = drive(container, prompt, meter, verify)
        elapsed = round(1000 * (time.monotonic() - start))
        state = assess_repository(run, base, {test: source, RELEASE: 'ready\n'})
        state['config_unchanged'] = run('git', 'config', '--null', '--list') == config
    success = delivered(row['stop'], [c['result'] for c in checks], state)
    return dict(row, task=task, arm=arm, image=image, base=base, checksum=checksum(task), client=CLIENT,
                events=meter.events, agent_ms=elapsed, seconds=round(time.monotonic() - started, 3),
                state=state, checks=checks, reward=int(success))


def require_controls(task, arm, controls):
    blank, proof = controls
    for value, row in enumerate(controls):
        events = row['events']
        if (row['task'] != task or row['arm'] != arm or row['client'] != CLIENT or row['error']
                or row['image'] != 'sha256:' + smoke.TASKS[task][1] or row['base'] != blank['base']
                or row['checksum'] != checksum(task) or row['stop'] != 'complete' or row['reward'] != value
                or len(events) != (7 if value else 2) or not all(runner.metered(e, CLIENT) for e in events)
                or events[1]['reasoning_replays'] != 1
                or events[0]['initial_sha256'] != blank['events'][0]['initial_sha256']):
            raise ValueError('unexpected release control')
        report.validate_candidate(row)
        report.activity_metrics(row)
    if (blank['outcomes'] != ['ok'] or blank['checks'] or not blank['state']['same_head']
            or blank['state']['correct'] or blank['state']['submitted'] or blank['state']['clean']
            or proof['checks'] != [dict(turn=2, result='failed'), dict(turn=4, result='passed')]
            or not delivered('complete', ['failed', 'passed'], proof['state'])):
        raise ValueError('independent release checks disagreed')
    return blank['events'][0]['initial_sha256']


def main():
    key = os.environ.pop('BENCH_MODEL_API_KEY', None)
    if sys.argv[1:] == ['plan'] and key is None:
        print(json.dumps(dict(include=plan())))
        return
    mode, task, arm = sys.argv[1:]
    if (task, arm) not in {(j['task'], j['client']) for j in plan()}:
        raise SystemExit('unapproved position')
    path = RESULTS / 'preflight.json'
    if mode == 'preflight' and key is None:
        prepared = prepare(task, True)
        with path.open('x') as out:
            controls = [trial(task, arm, prepared, sender) for sender in (synthetic, control)]
            json.dump(controls, out)
        require_controls(task, arm, controls)
        return
    if (mode != 'paid' or not key or not key.isascii() or not key.isprintable() or not key.strip()
            or not long_trials.permitted(os.environ, json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()),
                                         ref=REF)):
        raise SystemExit('not the authorized one-shot push')
    initial = require_controls(task, arm, json.loads(path.read_text()))
    prepared = prepare(task, False)
    with (RESULTS / 'paid.json').open('x') as out, (RESULTS / 'ledger.jsonl').open('x') as ledger:
        row = trial(task, arm, prepared, lambda data: runner.post(key.strip(), data, CLIENT), ledger, initial)
        json.dump(row, out)
    print(task, arm, 'reward', row['reward'], 'stop', row['stop'], 'attempts', len(row['events']))
    if row['error']:
        raise SystemExit('service, integration or metering failure')
    if row['stop'] not in ('request_budget', 'cost_budget'):
        report.validate_candidate(row)
        report.activity_metrics(row)


if __name__ == '__main__':
    main()
