"""Exercise the actual compiled worker with fixture responses and no credentials."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def serialize(messages):
    return ''.join(json.dumps(dict(id=f'fixture_{i}', model='deepseek-flash',
                                  choices=[dict(index=0, message=m,
                                                finish_reason='tool_calls' if m.get('tool_calls') else 'stop')]))
                   + '\n' for i, m in enumerate(messages))


def exercise(binary, messages, expected_exit=0, mode=None):
    ident = subprocess.check_output(['docker', 'create', '--network', 'none', '-i', '-w', '/tmp',
                                     'ubuntu:24.04', '/tmp/worker', '--isolated-harbor', 'fixture',
                                     *([mode] if mode else []), 'probe'], text=True).strip()
    try:
        subprocess.run(['docker', 'cp', str(binary), ident + ':/tmp/worker'], check=True)
        run = subprocess.run(['docker', 'start', '-ai', ident], input=serialize(messages), text=True, timeout=60,
                             stdout=subprocess.PIPE)
        assert run.returncode == expected_exit, (binary, run.returncode)
        return [json.loads(line) for line in run.stdout.splitlines()]
    finally:
        subprocess.run(['docker', 'rm', '-f', ident], check=True, stdout=subprocess.DEVNULL)


def actions(count, argv):
    fn = dict(name='run_process', arguments=json.dumps(dict(argv=argv, cwd='.')))
    return [dict(role='assistant', content=None, reasoning_content='fixture',
                 tool_calls=[dict(id=f'call_{i}', type='function', function=fn)]) for i in range(count)]


def read_actions(width, turns):
    replies = []
    args = json.dumps(dict(path='absent', offset=0, length=16))
    for turn in range(turns):
        calls = [dict(id=f'call_{turn}_{i}', type='function', function=dict(name='read_file', arguments=args))
                 for i in range(width)]
        message = dict(role='assistant', content=None, tool_calls=calls, reasoning_content='private-fixture')
        replies.append(message)
    return replies


def replay(client, requests, replies):
    from runner import Meter
    responses = iter(serialize(replies).encode().splitlines())
    meter = Meter(lambda _: (200, next(responses)), client)
    for request in requests:
        assert meter.request(request) is not None
    assert next(responses, None) is None
    return meter.events


def check_diagnostics(binary, limit=20):
    from report import stop_cause, validate_candidate
    from runner import mu_stop

    # At the same last request ID, a large batch can run out of Host record
    # slots before another kernel notification. Neither run used 20 dispatches.
    single = (1, 20, 41, 20, 'requests') if limit == 20 else (1, 32, 64, 32, 'steps')
    for width, turns, steps, observed, reason in ((8, 7, 64, 56, 'host_capacity'),
                                                   (3, 16, 64, 48, 'steps'),
                                                   (5, 11, 64, 53, 'steps'),
                                                   single, (9, 1, 1, 0, 'action_limit')):
        replies = read_actions(width, turns)
        start = time.monotonic()
        *requests, row = exercise(binary, replies, 1)
        seconds = time.monotonic() - start
        assert row['dispatch_limit'] == limit
        assert len(requests) == turns and row['steps'] == steps
        assert row['executed'] == row['observations'] == row['tool_errors'] == observed
        assert 'private-fixture' not in json.dumps(row)
        # Replay the same pairs through the meter, including the case where
        # dispatch 8 fails locally. No paid calls, token usage or scores.
        client = f'mu-{limit}'
        row.update(study='budget', client=client, events=replay(client, requests, replies), stop=mu_stop(row), error=None,
                   seconds=seconds, agent_ms=round(seconds * 1000))
        validate_candidate(row)
        assert stop_cause(row) == reason
        print(binary, reason, 'OK')


def check(binary, command, cap=2048, head=None):
    script = "printf '%s' 'a b'; printf '%070000d' 1 >&2; exit 7"
    argv = {'argv': ['/bin/bash', '-c', script], 'cwd': '.'}
    shell = {'command': script}
    valid, wrong = (shell, argv) if command == 'bash' else (argv, shell)
    other = 'run_process' if command == 'bash' else 'bash'
    calls = [dict(id=f'call_{i}', type='function', function=dict(name=name, arguments=json.dumps(args)))
             for i, (name, args) in enumerate([(command, valid), (command, wrong), (other, wrong),
                                               (command, {**valid, 'extra': 1})])]
    messages = [dict(role='assistant', content=None, reasoning_content='fixture', tool_calls=calls),
                dict(role='assistant', content='done')]
    first, second, summary = exercise(binary, messages)
    assert [t['function']['name'] for t in first['tools']] == ['read_file', 'write_file', 'edit_file', command]
    assert second['messages'][-5] == messages[0]
    observations = [json.loads(m['content']) for m in second['messages'][-4:]]
    actual = json.loads(observations[0]['output'])
    assert actual['exit_code'] == 7 and actual['stdout'] == 'a b'
    assert actual['stderr_truncated'] and not actual['output_incomplete']
    expected = '0' * 69999 + '1'
    if head is None:
        assert actual['stderr'] == expected[:cap]
    else:
        assert actual['stderr'] == dict(head=expected[:head], omitted_bytes=len(expected) - cap,
                                        tail=expected[len(expected) - (cap - head):])
    assert all(m['status'] == 'error' for m in observations)
    assert all(m['output'] == 'invalid tool or arguments' for m in observations[1:])
    assert summary['finish'] == 0 and summary['observations'] == summary['tool_errors'] == 4
    assert summary['invalid'] == 3 and summary['truncated'] == summary['nonzero'] == 1 and not summary['denied']
    assert summary['proposed'] == 4 and summary['validated'] == summary['authorized'] == summary['executed'] == 1
    assert summary['dispatches'] == 2 and not summary['summary_dispatches'] and summary['chat_error'] == 'none'
    assert summary['dispatch_limit'] == 20 and summary['steps'] == 6
    assert not any(summary[k] for k in ('incomplete', 'signals', 'not_started', 'tool_cleanup', 'cleanup_failed',
                                         'observation_missing'))
    print(binary, command, 'OK')
    return first


def check_memory():
    from report import stop_cause, validate_worker
    from runner import Meter, finished, mu_stop
    done = dict(role='assistant', content='done')
    summary = dict(source_revision=16, through_record=13, text='fixture', evidence=[3, 6, 9, 12])
    binary = 'build/mu-memory'
    for large in (False, True):
        replies = actions(5, ['printf', '%02048d', '1'] if large else ['pwd'])
        keep = exercise(binary, replies + [done], mode='mu-keep')
        extra = [dict(role='assistant', content=json.dumps(summary))] if large else []
        adaptive = exercise(binary, replies + extra + [done], mode='mu-adaptive')
        assert keep[:5] == adaptive[:5] and 'mu_progress' in keep[0]['messages'][0]['content']
        assert keep[-1]['generations'] == keep[-1]['summary_dispatches'] == 0
        assert adaptive[-1]['generations'] == 1 and adaptive[-1]['summary_dispatches'] == int(large)
        for result in (keep[-1], adaptive[-1]):
            validate_worker(result)
            assert result['dispatches'] == 6 and result['observations'] == 5
            assert not any(result[k] for k in ('finish', 'tool_errors', 'denied', 'archived_records'))
        projection = json.loads(adaptive[-2]['messages'][-1]['content'])
        assert projection['first_record'] == 13 and projection['source_revision'] == 16
        assert [r['record'] for r in projection['records']] == [13, 14, 15]
        prior = json.loads(projection['derived_summary'])
        if large:
            assert prior == summary and 'tools' not in adaptive[5]
            prior = json.loads(json.loads(adaptive[5]['messages'][1]['content'])['historical_evidence'])
        assert prior['kind'] == 'mu_progress' and [r['record'] for r in prior['records']] == list(range(1, 13))
        # Pass the real packets through the production meter with a fake transport.
        def send(payload):
            wire = json.loads(payload)
            assert ('tools' in wire) == ('tool_choice' in wire) == (not large or len(meter.events) != 6)
            return 200, b'{"choices":[{"message":{},"finish_reason":"stop"}]}'
        meter = Meter(send, 'mu-adaptive')
        for packet in adaptive[:-1]:
            assert meter.request(packet)
        assert sum(e['summary'] for e in meter.events) == int(large)
    # Only the main task may execute tools. A proposed summary action
    # reaches the zero-capacity kernel unless Chat rejects the batch first.
    for width, finish in ((0, 0), (1, 5), (8, 5), (9, 3)):
        messages = replies + (read_actions(width, 1) if width else [done])
        *requests, failed = exercise(binary, messages, 1, 'mu-adaptive')
        assert failed['session_error'] == 4 and not failed['generations']
        assert failed['dispatches'] == 5 and failed['summary_dispatches'] == 1
        assert failed['executed'] == failed['observations'] == 5 and failed['summary_finish'] == finish
        failed.update(study='memory', client='mu-adaptive', events=replay('mu-adaptive', requests, messages),
                      error=None, stop=mu_stop(failed))
        validate_worker(failed)
        assert finished(failed) and stop_cause(failed) == 'summary_failed'


if __name__ == '__main__':
    if 'BENCH_MODEL_API_KEY' in os.environ or not __debug__:
        raise SystemExit('Preflight requires assertions and no API key.')
    if sys.argv[1] == 'diagnostics':
        check_diagnostics(Path('build/mu-worker'))
        sys.exit(0)
    control = check(Path('build/mu-worker'), 'run_process')
    if sys.argv[1] == 'command':
        candidate = check(Path('build/mu-bash'), 'bash')
        # Nothing but the single command schema may differ on turn one.
        control['tools'].pop()
        candidate['tools'].pop()
        assert control == candidate
    elif sys.argv[1] == 'prompt':
        candidate = check(Path('build/mu-short'), 'run_process')
        system = control['messages'][0]
        assert system['role'] == 'system'
        text = system['content']
        start = text.index('A mu_context_projection after the task')
        end = text.index('Give a concise final answer', start)
        system['content'] = text[:start] + text[end:]
        assert control == candidate
    elif sys.argv[1] == 'budget':
        for limit in (20, 40):
            check_diagnostics(f'build/mu-{limit}', limit)
        # One action per turn: 20 dispatches vs 32 (the unchanged 64-step ceiling).
        replies = actions(32, ['pwd'])
        short = exercise('build/mu-20', replies[:20], 1)
        long = exercise('build/mu-40', replies, 1)
        assert short[0] == control and short[:-1] == long[:20]
        for result, count, session, finish in [(short, 20, 3, -1), (long, 32, 0, 4)]:
            summary = result[-1]
            assert summary['dispatches'] == summary['observations'] == len(result) - 1 == count
            assert summary['session_error'] == session and summary['finish'] == finish
            assert not summary['tool_errors'] and not summary['denied']
    elif sys.argv[1] == 'memory':
        check_memory()
    elif sys.argv[1] == 'position':
        for head in (2048, 0, 1024):
            assert control == check(Path(f'build/mu-head-{head}'), 'run_process', head=head)
    elif sys.argv[1] == 'capture':
        for kib in (2, 16, 64):
            cap = kib * 1024
            candidate = check(Path(f'build/mu-{kib}k'), 'run_process', cap)
            fn = candidate['tools'][-1]['function']
            assert f'Captures {cap} bytes' in fn['description']
            fn['description'] = fn['description'].replace(f'Captures {cap} bytes', 'Captures 2048 bytes')
            assert control == candidate
    else:
        raise ValueError('unknown preflight')
