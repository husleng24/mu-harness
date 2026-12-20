"""Exercise the actual compiled worker with fixture responses and no credentials."""
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager


# Raw window before rebuild, groups retained, native turns out of 75.
LONG_MODES = {'--long': (2, 2, 2), '--checkpoint=2,1': (2, 1, 38), '--checkpoint=3,1': (3, 1, 50),
              '--checkpoint=4,2': (4, 2, 50), '--checkpoint': (8, 2, 64)}


def reply(i, message):
    return dict(id=f'fixture_{i}', model='deepseek-flash',
                usage=dict(prompt_tokens=10, completion_tokens=5, total_tokens=15,
                           prompt_cache_hit_tokens=0, prompt_cache_miss_tokens=10),
                choices=[dict(index=0, message=message,
                              finish_reason='tool_calls' if message.get('tool_calls') else 'stop')])


def serialize(messages):
    return ''.join(json.dumps(reply(i, m)) + '\n' for i, m in enumerate(messages))


@contextmanager
def worker_container(binary, mode=None, *, task='probe', model=None):
    if model is None:
        model = 'deepseek-ai/DeepSeek-V4.1-Flash' if mode in LONG_MODES else 'fixture'
    ident = subprocess.check_output(['docker', 'create', '--network', 'none', '-i', '-w', '/tmp',
                                     'ubuntu:24.04', '/tmp/worker', '--isolated-harbor', model,
                                     *([mode] if mode else []), task], text=True).strip()
    try:
        subprocess.run(['docker', 'cp', str(binary), ident + ':/tmp/worker'], check=True)
        yield ident
    finally:
        subprocess.run(['docker', 'rm', '-f', ident], check=True, stdout=subprocess.DEVNULL)


def exercise(binary, messages, expected_exit=0, mode=None):
    return run_wire(binary, serialize(messages), expected_exit, mode)


def run_wire(binary, wire, expected_exit, mode):
    with worker_container(binary, mode) as ident:
        run = subprocess.run(['docker', 'start', '-ai', ident], input=wire, text=True, timeout=60,
                             stdout=subprocess.PIPE)
        assert run.returncode == expected_exit, (binary, run.returncode)
        return [json.loads(line) for line in run.stdout.splitlines()]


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
    # Fixture usage has no billable time. Keep synthetic pricing independent of the test clock.
    for event in meter.events:
        event['utc'] = 1797091200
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
        # dispatch 8 fails locally. Usage is synthetic. No paid calls or scores.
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


def batch(turn, *calls):
    return dict(role='assistant', content=None, reasoning_content='private-fixture', tool_calls=[
        dict(id=f'call_{turn}_{i}', type='function', function=dict(name=name, arguments=json.dumps(args)))
        for i, (name, args) in enumerate(calls)])


def require_batch(messages, sent, request):
    """Verify the exact arguments and associations before using any output."""
    calls = sent['tool_calls']
    size = len(calls)
    if messages[-1]['role'] != 'user':
        if (len(messages) <= size or messages[-size-1] != sent or
                any(m['role'] != 'tool' or m['tool_call_id'] != call['id']
                    for call, m in zip(calls, messages[-size:], strict=True))):
            raise ValueError('wrong native calls or observations')
        return
    rows = json.loads(messages[-1]['content'])['records'][-2*size-1:]
    if len(rows) != 2*size+1 or rows[0]['kind'] != 'decision' or rows[0]['request'] != request:
        raise ValueError('missing projected decision')
    for i, call in enumerate(calls, 1):
        proposal, observation = rows[i], rows[size+i]
        if (proposal['kind'] != 'proposal_not_authorization' or proposal['request'] != request
                or proposal['action'] != i or proposal['name'] != call['function']['name']
                or proposal['arguments'] != call['function']['arguments']
                or observation['kind'] != 'observation' or observation['model_request'] != request
                or observation['request'] != request+i or observation['action'] != i):
            raise ValueError('wrong projected calls or observations')


def file_scripts(commands, send):
    """Only send short argv after observing exact writes and independent reads."""
    from argv_probe import check_outputs, check_sources, observations
    files = {f'case-{i}.sh': cmd.argv[2] for i, cmd in enumerate(commands)}

    def run(turn, calls):
        sent = batch(turn, *calls)
        messages = send(sent)
        # Each previous decision issued one action for every fixture.
        require_batch(messages, sent, 1 + turn * (1 + len(files)))
        return messages

    writes = run(0, [('write_file', dict(path=p, content=s, overwrite=False)) for p, s in files.items()])
    if not all(v.get('applied') is True for v in observations(writes, len(files))):
        raise ValueError('missing script replacement')
    reads = run(1, [('read_file', dict(path=p, offset=0, length=4096)) for p in files])
    check_sources(reads, files)
    results = run(2, [('run_process', dict(cwd='.', argv=['bash', p])) for p in files])
    check_outputs(results, commands)


def read_packet(stream, deadline, limit):
    """The worker waits for our answer between packets, even with a partial pipe read."""
    line = bytearray()
    while not line.endswith(b'\n'):
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([stream], [], [], left)[0]:
            raise TimeoutError('worker reply did not finish')
        part = stream.read1(limit + 1 - len(line))
        if not part or len(line) + len(part) > limit:
            raise ValueError('missing or oversized worker reply')
        line.extend(part)
    return json.loads(line)


def check_file_scripts(commands):
    from runner import LIMIT
    with worker_container('build/mu-worker', '--long') as ident, subprocess.Popen(
            ['docker', 'start', '-ai', ident], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        deadline = time.monotonic() + 60

        def send(message):
            proc.stdin.write(serialize([message]).encode())
            proc.stdin.flush()
            return read_packet(proc.stdout, deadline, LIMIT)['messages']

        try:
            read_packet(proc.stdout, deadline, LIMIT)
            file_scripts(commands, send)
            proc.stdin.write(serialize([dict(role='assistant', content='done')]).encode())
            proc.stdin.close()
            row = read_packet(proc.stdout, deadline, LIMIT)
            proc.wait(timeout=max(0, deadline - time.monotonic()))
        finally:
            if proc.poll() is None:
                proc.kill()
        assert proc.returncode == 0 and row['dispatches'] == 4
        assert row['outcomes'] == ['replaced'] * len(commands) + ['ok'] * (2 * len(commands))
        assert row['executed'] == row['observations'] == 3 * len(commands)


def check_scripts():
    """Exercise both multiline representations and reject whole invalid Chat batches."""
    from argv_probe import SCRIPT_SETS, check_outputs, examples

    for group in (None, *SCRIPT_SETS):
        commands = [command for _, _, _, (command,), _ in examples(None, group)]
        calls = [('run_process', dict(cwd='.', argv=c.argv)) for c in commands]
        sent = batch(0, *calls)
        *packets, row = exercise('build/mu-worker', [sent, dict(role='assistant', content='done')],
                                 mode='--long')
        assert len(packets) == row['dispatches'] == 2
        assert row['outcomes'] == ['ok'] * len(calls) and row['executed'] == len(calls)
        require_batch(packets[-1]['messages'], sent, 1)
        check_outputs(packets[-1]['messages'], commands)
        if group:
            check_file_scripts(commands)
        print(group or 'argv', len(commands), 'exact outputs', 'inline and file' if group else 'direct')

    def rejected(message, reason):
        wire = reply(0, message)
        if reason == 'length':
            wire['choices'][0]['finish_reason'] = 'length'
        _, row = run_wire('build/mu-worker', json.dumps(wire) + '\n', 1, '--long')
        assert row['dispatches'] == 1 and row['chat_error'] == reason
        assert row['proposed'] == row['validated'] == row['authorized'] == row['executed'] == row['observations'] == 0
        assert row['outcomes'] == [] and row['steps'] == 1

    first = ('write_file', dict(path='must-not-run', content='prefix', overwrite=False))
    other = ('run_process', dict(cwd='.', argv=['printf', 'second']))
    for invalid in (r'{"argv":["bash" "-c","true"],"cwd":"."}', r'{"argv":["\q"]}', '{}{}'):
        message = batch(0, first, other)
        message['tool_calls'][1]['function']['arguments'] = invalid
        rejected(message, 'arguments')
    duplicate = batch(0, first, other)
    duplicate['tool_calls'][1]['id'] = duplicate['tool_calls'][0]['id']
    rejected(duplicate, 'duplicate_id')
    rejected(batch(0, first, other), 'length')
    for width in (9, 10):
        rejected(batch(0, first, *[other] * (width - 1)), 'action_limit')
    print('7 rejected Chat batches, no authorizations or executions')


def check_long_arguments(mode):
    """Match the observed batch counts, never reconstruct private arguments."""
    from report import activity_metrics, validate_candidate
    from runner import LONG, mu_stop

    client = 'mu-checkpoint' if mode == '--checkpoint' else 'mu-long'
    write = ('write_file', dict(path='note', content='ok', overwrite=False))
    read = ('read_file', dict(path='note', offset=0, length=2))
    prefix = [batch(0, write, read)] + [batch(i, read, read, read) for i in range(1, 74)]
    command = ('run_process', dict(cwd='.', argv=['cat', 'note']))
    for issue, index in ((None, None), ('escape', 2), ('delimiter', 0)):
        last = batch(74, command, read, read)
        replies = prefix + [last]
        if issue == 'escape':
            last['tool_calls'][index]['function']['arguments'] = r'{"path":"private-fixture\q"}'
        elif issue == 'delimiter':
            last['tool_calls'][index]['function']['arguments'] = '{"argv":["echo" "private-fixture"],"cwd":"."}'
        else:
            replies.append(dict(role='assistant', content='done'))
        start = time.monotonic()
        *packets, row = exercise('build/mu-worker', replies, int(issue is not None), mode)
        seconds = time.monotonic() - start
        events = replay(client, packets, replies)
        assert len(events) == row['dispatches'] == (75 if issue else 76)
        total = 221 if issue else 224
        assert row['proposed'] == row['authorized'] == row['executed'] == row['observations'] == total
        assert row['steps'] == total + len(events) and row['outcomes'] == ['replaced'] + ['ok'] * (total - 1)
        assert row['chat_error'] == ('arguments' if issue else 'none')
        assert 'private-fixture' not in json.dumps([row, events])
        if mode == LONG[client]:
            row.update(client=client, events=events, stop=mu_stop(row), error=None, seconds=seconds,
                       agent_ms=round(seconds * 1000))
            validate_candidate(row)
            assert activity_metrics(row)['replacements'] == 1
        if issue:
            assert events[-1]['argument_issue'] == issue and events[-1]['argument_index'] == index
        else:
            assert all('argument_issue' not in event for event in events)
        print(mode, 'batch', row['chat_error'], issue, 'dispatches', len(events), 'executed', total, 'steps', row['steps'])


def check_stream_budget(binary, baseline=False):
    """A smaller diagnostic must leave each captured observation addressable."""
    command = ('run_process', dict(cwd='.', argv=['printf', '%s%02050d', 'x' * 145, '0']))
    prefix = [batch(i, command, command) for i in range(100)]
    # The same repeated command crosses the 64 KiB limit on both builds.
    *packets, row = exercise(binary, prefix, 1, '--long')
    stop = len(packets)
    assert row['session_error'] == 1 and row['chat_error'] == 'none'
    assert row['dispatches'] == stop and row['executed'] == row['truncated'] == 2 * stop
    print(binary, 'truncated streams: resource stop after', stop, 'batches')
    if baseline:
        assert stop <= 90
        return
    assert 90 < stop < len(prefix)
    detail = row['resource']
    assert set(detail) == {'stage', 'limit_bytes', 'required_bytes'} and detail['stage'] == 'summary'
    assert detail['limit_bytes'] == 65536 and detail['required_bytes'] > 65536
    assert row['host_error'] == 7 and row['finish'] == -1 and not row['summary_dispatches']
    assert row['observations'] == 2 * stop and len(row['outcomes']) == 2 * stop
    print(binary, 'resource', detail)
    lookup = batch(90, ('read_evidence', dict(source_revision=451, record=4)))
    *packets, row = exercise(binary, prefix[:90] + [lookup, dict(role='assistant', content='done')], mode='--long')
    original = json.loads(packets[1]['messages'][-2]['content'])['output']
    assert json.loads(original)['stdout_truncated']
    view = json.loads(packets[90]['messages'][-1]['content'])
    events = json.loads(view['derived_summary'])['events']
    assert [e['record'] for e in events] == [i * 5 + j for i in range(88) for j in (4, 5)]
    assert all(e['detail'].endswith(' truncated=stdout') for e in events)
    restored = json.loads(packets[91]['messages'][-1]['content'])['records'][-1]
    assert restored['status'] == 'ok' and restored['output'] == original
    assert row['truncated'] == 180 and row['executed'] == 181 and not row['tool_errors'] and 'resource' not in row
    print(binary, 'truncated streams:', len(view['derived_summary'].encode()), 'bytes, restored record 4')


def check_search_ranges(binary, baseline=False):
    """Follow only the ranges the tool suggested, deduplicating exact triples."""
    code = "const base = 13\nfunc scale(x) {\n  return base * x\n}\nprint(scale(3))\n"
    setup = batch(0, ('run_process', dict(cwd='.', argv=['sh', '-ec', 'mkdir src; truncate -s 524289 src/large'])),
                  ('write_file', dict(path='src/code', content=code, overwrite=False)))
    scope = {} if baseline else dict(file_pattern='*')
    search = batch(1, *(('search_text', dict(directory='src', query=q, **scope)) for q in ('scale(', 'missing')))
    done = dict(role='assistant', content='done')
    *packets, row = exercise(binary, [setup, search, done], mode='--long')
    assert row['outcomes'] == ['ok', 'replaced', 'partial', 'partial']
    hits, miss = [json.loads(json.loads(m['content'])['output']) for m in packets[2]['messages'][-2:]]
    assert [m['snippet'] for m in hits['matches']] == ['func scale(x) {', 'print(scale(3))']
    assert not miss['matches']
    ranges = dict.fromkeys((m['path'], m['offset'], m['length']) for m in hits['matches'])
    reads = batch(2, *(('read_file', dict(path=p, offset=o, length=n)) for p, o, n in ranges))
    listing = batch(3, ('find_paths', dict(directory='src', pattern='code')))
    # Replay the same prefix in a fresh container, with those reads appended.
    *again, row = exercise(binary, [setup, search, reads, listing, done], mode='--long')
    assert packets == again[:3] and not row['tool_errors']
    view = json.loads(again[-1]['messages'][-1]['content'])
    outputs = [json.loads(r['output']) for r in view['records'] if r['kind'] == 'observation']
    text = [r['content'] for r in outputs if 'content' in r]
    events = json.loads(view['derived_summary'])['events']
    details = [e['detail'] for e in events if e['tool'] == 'search_text']
    if baseline:
        assert details == ['complete=no'] * 2 and text == [m['snippet'] for m in hits['matches']]
    else:
        assert details == [f'complete=no matches={n} first_gap=file_limit' for n in (2, 0)]
        assert text == [code]
        scoped = batch(1, *(('search_text', dict(directory='src', query=q, file_pattern='co*'))
                            for q in ('scale(', 'missing')))
        *narrow, stats = exercise(binary, [setup, scoped, done], mode='--long')
        assert stats['outcomes'] == ['ok', 'replaced', 'ok', 'ok']
        results = [json.loads(json.loads(m['content'])['output']) for m in narrow[2]['messages'][-2:]]
        assert all(r['complete'] and not r['skipped'] and not r['first_gap'] for r in results)
        assert [r['matches'] for r in results] == [hits['matches'], miss['matches']]
        print(binary, 'scoped search', [len(r['matches']) for r in results], 'both complete')
    print(binary, 'search', len(ranges), 'reads', sum(len(t.encode()) for t in text), 'bytes',
          'body', code in text, 'distinct summaries', len(set(details)))


def check_lookup_effects(binary, baseline=False):
    """Fetching an old failure or mutation must not count its effects again."""
    read = ('read_file', dict(path='sample', offset=0, length=3))
    replies = [batch(0, ('write_file', dict(path='sample', content='abc', overwrite=False)),
                     ('run_process', dict(cwd='.', argv=['sh', '-c', 'echo expected >&2; exit 7']))),
               batch(1, read), batch(2, read),
               batch(3, *(('read_evidence', dict(source_revision=12, record=i)) for i in (4, 5))),
               dict(role='assistant', content='done')]
    *packets, row = exercise(binary, replies, mode='--long')
    initial = [json.loads(m['content']) for m in packets[1]['messages'][-2:]]
    snapshot = json.loads(packets[3]['messages'][-1]['content'])
    events = json.loads(snapshot['derived_summary'])['events']
    retrieved = json.loads(packets[4]['messages'][-1]['content'])['records'][-2:]
    assert [v['status'] for v in initial] == ['ok', 'error']
    assert [v['status'] for v in retrieved] == ['ok', 'ok']
    assert [v['output'] for v in retrieved] == [v['output'] for v in initial]
    assert [e['record'] for e in events] == [4, 5] and events[1]['status'] == 'error'
    assert ('stderr_text=expected\n' in events[1]['detail']) == (not baseline)
    assert row['executed'] == 6 and row['tool_errors'] == 1
    assert row['nonzero'] == (2 if baseline else 1)
    assert row['outcomes'] == ['replaced', 'exit_nonzero', 'ok', 'ok', 'replaced' if baseline else 'ok', 'ok']
    print(binary, 'lookup', row['outcomes'].count('replaced'), 'replacements', row['nonzero'], 'nonzero exits')


def check_file_failures(binary, baseline=False):
    """Preserve the failed attempt and the observed reason across a history cut."""
    ranges = [dict(path=path, offset=start, length=3) for path, start in
              [('folder', 0), ('absent', 0), ('absent', 3)]]
    initial = batch(0, ('write_file', dict(path='sample', content='aba', overwrite=False)),
                    *[('edit_file', dict(path='sample', old_text=old, new_text='private')) for old in ('c', 'a')],
                    ('run_process', dict(cwd='.', argv=['mkdir', 'folder'])),
                    *[('read_file', args) for args in ranges])
    read = ('read_file', dict(path='sample', offset=0, length=3))
    for mode in ('--long', '--checkpoint'):
        trigger = LONG_MODES[mode][0]
        replies = [initial, *(batch(i, read) for i in range(1, trigger + 1)), dict(role='assistant', content='done')]
        *packets, row = exercise(binary, replies, mode=mode)
        codes = ['read_open' if baseline else 'read_directory', 'read_open', 'read_open']
        assert row['outcomes'] == ['replaced', 'error', 'error', 'ok', *codes] + ['ok'] * trigger
        failures = [json.loads(m['content']) for m in packets[1]['messages'][-7:]]
        snapshot = json.loads(packets[-1]['messages'][-1]['content'])
        events = json.loads(snapshot['derived_summary'])['events']
        assert json.loads(snapshot['records'][-1]['output'])['content'] == 'aba'
        assert len(events) == 7 and 'private' not in snapshot['derived_summary']
        for failure, event, reason in zip(failures[1:3], events[1:3], ('no_match', 'multiple_matches'), strict=True):
            report = json.loads(failure['output'])
            assert report['error'] == reason and report['change'] is None and report['applied'] is False
            assert failure['status'] == event['status'] == 'error'
            assert event.get('key') == (None if baseline else 'sample')
            assert event['detail'] == 'applied=no durability_confirmed=no cleanup_pending=no' + (
                '' if baseline else ' error=' + reason)
        print(binary, mode, 'distinct edit failures', len({e['detail'] for e in events[1:3]}))
        for failure, event, args, code in zip(failures[4:], events[4:], ranges, codes, strict=True):
            report = json.loads(failure['output'])
            assert report['code'] == code and report['cleanup_error'] == 'none'
            assert not {'path', 'content', 'size_bytes', 'matches'}.intersection(report)
            assert failure['status'] == event['status'] == 'error' and event['detail'] == failure['output']
            assert event.get('key') == (None if baseline else 'read_file {path} @{offset}+{length}'.format(**args))
        print(binary, mode, 'distinct failed reads', len({e.get('key') for e in events[4:]}))


def check_continuation(mode):
    """Resume a split UTF-8 read using only the position retained outside the raw window."""
    text = 'x' * 4095 + '中end'
    write = ('write_file', dict(path='sample', content=text, overwrite=False))
    read = ('read_file', dict(path='sample', offset=0, length=4096))
    listing = ('find_paths', dict(directory='.', pattern='sample'))
    prefix = [batch(0, write, read)] + [batch(i, listing) for i in range(1, LONG_MODES[mode][0] + 1)]
    done = dict(role='assistant', content='done')
    *packets, row = exercise('build/mu-worker', [*prefix, done], mode=mode)
    first = json.loads(json.loads(packets[1]['messages'][-1]['content'])['output'])
    projection = json.loads(packets[-1]['messages'][-1]['content'])
    state, = json.loads(projection['derived_summary'])['states']
    assert state['key'] == 'read_file sample @0+4096' and not row['tool_errors']
    assert not any(r.get('record') == state['record'] for r in projection['records'])
    offset = int(state['last'].split(' next_offset=')[1].split()[0])
    assert offset == first['bytes'] == first['next_offset'] == 4095
    resume = batch(len(prefix), ('read_file', dict(path='sample', offset=offset, length=4096)))
    *again, row = exercise('build/mu-worker', [*prefix, resume, done], mode=mode)
    assert packets == again[:-1] and not row['tool_errors']
    result = json.loads(again[-1]['messages'][-1]['content'])
    last = json.loads((result['records'][-1] if 'records' in result else result)['output'])
    assert not last['more'] and 'next_offset' not in last and first['content'] + last['content'] == text
    print(mode, 'resume at byte', offset, 'reconstructed', len(text.encode()), 'bytes')


def check_edit_preview(binary, baseline=False):
    before = 'x' * 3000 + 'OLD' + 'z' * 2997
    replies = [batch(0, ('write_file', dict(path='sample', content=before, overwrite=False))),
               batch(1, ('edit_file', dict(path='sample', old_text='OLD', new_text='NEW'))),
               batch(2, ('read_file', dict(path='sample', offset=3000, length=3))),
               dict(role='assistant', content='done')]
    *packets, row = exercise(binary, replies, mode='--long')
    assert row['outcomes'] == ['replaced', 'replaced', 'ok']
    result = json.loads(packets[2]['messages'][-1]['content'])['output']
    change = json.loads(result)['change']
    observed = json.loads(packets[3]['messages'][-1]['content'])['records'][-1]
    read = json.loads(observed['output'])
    assert read['content'] == 'NEW' and read['more']
    assert read.get('next_offset') == (None if baseline else 3003)
    assert change['preview_truncated'] and change['before_bytes'] == change['after_bytes'] == 6000
    start = change.get('preview_offset', 0)
    left, right = change['before_preview'], change['after_preview']
    if baseline:
        assert start == 0 and left == right == before[:2048]
    else:
        assert start == 2936 and left == before[start:3067] and right == left.replace('OLD', 'NEW')
    print(binary, 'edit', len(result.encode()), 'observation bytes', len(left) + len(right), 'preview bytes',
          'visible', left != right)


def check_history(layout, mode, packets, replies):
    """Verify the exact native suffix, association and privacy at every boundary."""
    from os.path import commonprefix

    trigger, keep, expected = LONG_MODES[mode]
    start = native = shared = total = peak = raw = 0
    previous = b''
    for turn, packet in enumerate(packets):
        messages = packet['messages']
        if turn > trigger and (turn - keep) % (trigger - keep + 1) == 0:
            start = turn
        assert messages[:2] == packets[0]['messages']
        assert ('read_evidence' in [t['function']['name'] for t in packet['tools']]) == bool(start)
        if start:
            projection = messages[2]
            assert projection['role'] == 'user' and 'private-fixture' not in projection['content']
            assert projection == packets[start]['messages'][2]
            content = json.loads(projection['content'])
            assert content['source_revision'] == 1 + sum(1 + 2*len(r['tool_calls']) for r in replies[:start])
            assert sum(r['kind'] == 'decision' for r in content['records']) == keep
        tail = iter(messages[3 if start else 2:])
        for reply in replies[start:turn]:
            assert next(tail) == reply
            for call in reply['tool_calls']:
                result = next(tail)
                assert result['role'] == 'tool' and result['tool_call_id'] == call['id']
                assert json.loads(result['content'])['status'] == 'ok'
        assert next(tail, None) is None
        raw += turn - start + (keep if start else 0)
        native += int(turn > start)
        current = json.dumps(packet, ensure_ascii=False, separators=(',', ':')).encode()
        total += len(current)
        peak = max(peak, len(current))
        shared += len(commonprefix([previous, current]))
        previous = current
    assert native == expected
    print(json.dumps(dict(layout=layout, mode=mode, requests=len(packets), native=native, raw=raw,
                          total=total, shared=shared, peak=peak, unshared=total-shared)))


def check_long_prefix():
    """Compare key orders on the same packets. Never replay external command strings."""
    from os.path import commonprefix

    def synthetic(name, group, offset):
        if name == 'run_process':
            # The first group occurs only once. All other commands are inert.
            args = ['sh', '-ec', "mkdir sample; printf '%5120s' x > sample/data"] if group == 1 else ['echo', str(group)]
            return name, dict(cwd='.', argv=args)
        if name == 'read_file':
            return name, dict(path='sample/data', offset=offset, length=4096)
        if name == 'search_text':
            return name, dict(directory='sample', file_pattern='*', query=str(group))
        assert name == 'find_paths'
        return name, dict(directory='sample', pattern=f'{group}*')

    def compact(obj):
        return json.dumps(obj, ensure_ascii=False, separators=(',', ':'))

    shape = Path('benchmarks/harbor/httpx-shape.jsonl')
    turns = [json.loads(line) for line in shape.read_text().splitlines()]
    assert len(turns) == 74 and sum(map(len, turns)) == 221
    for layout in ('distinct', 'repeated', 'read-heavy'):
        replies = []
        for i, turn in enumerate(turns):
            calls = []
            for j, (name, group) in enumerate(turn):
                # The control keeps batch sizes but issues one command every
                # five turns. Most of its stable bytes are file state.
                if layout == 'read-heavy':
                    name = 'run_process' if not j and i % 5 == 0 else 'read_file'
                calls.append(synthetic(name, group, group if layout == 'repeated' else 8*i+j))
            replies.append(batch(i, *calls))
        replies.append(dict(role='assistant', content='done'))
        *packets, row = exercise('build/mu-worker', replies, mode='--long')
        assert len(packets) == 75 and row['executed'] == 221 and row['outcomes'] == ['ok'] * 221, row
        check_history(layout, '--long', packets, replies)
        for mode in LONG_MODES:
            if mode == '--long':
                continue
            *segmented, other = exercise('build/mu-worker', replies, mode=mode)
            assert other == row and len(segmented) == len(packets)
            assert segmented[:3] == packets[:3]
            check_history(layout, mode, segmented, replies)
        for first, second in [('events', 'states'), ('states', 'events')]:
            total = shared = 0
            previous = b''
            for packet in packets:
                last = packet['messages'][-1]
                if last['role'] == 'user':
                    projection = json.loads(last['content'])
                    if 'derived_summary' in projection:
                        view = json.loads(projection['derived_summary'])
                        alternate = {'kind': view['kind'], first: view[first], second: view[second],
                                     'source_revision': view['source_revision'], 'first_record': view['first_record']}
                        assert alternate == view and len(compact(alternate)) == len(projection['derived_summary'])
                        if first == 'events':
                            assert compact(alternate) == projection['derived_summary']
                        projection['derived_summary'] = compact(alternate)
                        last['content'] = compact(projection)
                current = compact(packet).encode()
                total += len(current)
                shared += len(commonprefix([previous, current]))
                previous = current
            print('mixed prefix', layout, first, shared, 'of', total)


def check_feedback():
    """Measure error feedback, replacements and a command with reordered JSON keys."""
    from runner import mu_stop
    from report import activity_metrics, validate_candidate
    read = dict(path='note', offset=0, length=1)
    test = ('run_process', dict(cwd='.', argv=['grep', '-q', 'done', 'note']))
    replies = [
        batch(0, ('read_file', read),
              ('write_file', dict(path='note', content='é', overwrite=False)),
              ('run_process', dict(cwd='.', argv=['sh', '-c', r"printf '\000' > binary"]))),
        batch(1, ('read_file', read), ('read_file', dict(read, offset=5)),
              ('read_file', dict(read, path='binary')), test,
              ('run_process', dict(cwd='absent-dir', argv=['pwd']))),
        batch(2, ('read_file', dict(read, length=2)),
              ('edit_file', dict(path='note', old_text='é', new_text='done'))),
        batch(3, ('run_process', dict(argv=test[1]['argv'], cwd='.'))),
        dict(role='assistant', content='done')]
    *requests, row = exercise('build/mu-worker', replies)
    assert row['outcomes'] == ['read_open', 'replaced', 'ok', 'read_utf8', 'read_offset', 'read_nul',
                                'exit_nonzero', 'cwd_unavailable', 'ok', 'replaced', 'ok']
    assert row['observations'] == 11 and row['tool_errors'] == 6 and row['not_started'] == 1
    assert not any(s in json.dumps(row) for s in ('note', 'private-fixture', 'grep', 'binary', 'absent-dir', 'pwd'))
    events = replay('mu-output-16384', requests, replies)
    row.update(study='output', client='mu-output-16384', events=events, stop=mu_stop(row), error=None,
               seconds=1, agent_ms=1000)
    validate_candidate(row)
    metrics = activity_metrics(row)
    assert metrics['read_failures'] == 4 and metrics['read_again'] == 2
    assert metrics['first_replacement'] == 1 and metrics['last_replacement'] == 3
    assert metrics['rerun_after'] == metrics['rerun_ok'] == 1
    print('Published read failures, replacements and repeated command OK')


def paired_trial(stage, client, replies):
    """Run the actual worker and give the offline replay the study's task identity."""
    from runner import mu_stop, tasks_for, worker_command
    binary, flags = worker_command(client)
    assert not flags
    *requests, row = exercise('build/' + binary, replies)
    task, checksum = next(iter(tasks_for(stage).items()))
    row.update(client=client, task=task, checksum=checksum, study=stage, sample=1, seconds=1,
               agent_ms=1000, stop=mu_stop(row), events=replay(client, requests, replies), error=None, reward=0)
    assert 'private-' not in json.dumps(row)
    return requests, row


def check_path():
    """Check one schema change or one rejection message against the same transcript."""
    from report import trial
    from runner import STUDIES
    note = dict(path='note', content='private-value', overwrite=False)
    invalid = [('write_file', dict(note, path=p)) for p in ('/tmp/note', './note', '../note', 'dir//note')]
    replies = [batch(0, *invalid), batch(1, ('write_file', note)),
               batch(2, ('write_file', dict(note, content='replacement'))),
               batch(3, ('read_file', dict(path='note', offset=0, length=24))),
               dict(role='assistant', content='done')]
    control = None
    for client in STUDIES['path']:
        requests, row = paired_trial('path', client, replies)
        assert row['outcomes'] == ['invalid'] * 4 + ['replaced', 'error', 'ok']
        assert row['validated'] == row['authorized'] == row['executed'] == 3
        record = trial(row)
        assert record['write_observations'] == 6 and record['invalid_write_other'] == 3
        assert record['first_write_absolute'] == record['write_next_turn'] == 1
        assert record['write_replacements'] == 1 and record['reward'] == 0
        results = [json.loads(m['content']) for m in requests[-1]['messages'] if m['role'] == 'tool']
        assert len(results) == 7 and json.loads(results[5]['output'])['error'] == 'already_exists'
        assert json.loads(results[6]['output'])['content'] == note['content']
        assert len(requests) == 5
        assert all(r == dict(status='error', output='invalid tool or arguments') for r in results[1:4])
        for turn, packet in enumerate(requests):
            if client == 'mu-feedback' and turn:
                # The same observation recurs in every full history after rejection.
                first = next(m for m in packet['messages'] if m['role'] == 'tool')
                assert first['tool_call_id'] == 'call_0_0'
                assert json.loads(first['content']) == dict(status='error', output=(
                    'write_file rejected before execution. Use a workspace-relative path like src/main.c '
                    'without a leading /.'))
                first['content'] = next(m['content'] for m in control[turn]['messages'] if m['role'] == 'tool')
            write = packet['tools'][1]['function']
            assert write['name'] == 'write_file'
            path = write['parameters']['properties']['path']
            if client == 'mu-path':
                description = path.pop('description')
                assert 'workspace-relative' in description and 'src/main.c' in description
            assert path == {'type': 'string'}
        if control is None:
            control = requests
        else:
            assert requests == control
        print(client, 'five paired requests OK, request bytes', [e['request_bytes'] for e in row['events']])


def remove_hints(packet, client):
    from tool_hints import HINTS
    tools = {t['function']['name']: t['function']['parameters']['properties'] for t in packet['tools']}
    for name, fields in HINTS.get(client, {}).items():
        for field, expected in fields.items():
            assert tools[name][field].pop('description') == expected


def check_reading(stage):
    """Correlate redacted shapes with real validation, then compare all request fields."""
    from report import trial
    from runner import STUDIES
    read = dict(path='private-note', offset=0, length=4096)
    invalid = [dict(read, **kw) for kw in (dict(path='/private-note'), dict(path='./note'), dict(offset=-1),
               dict(offset=True), dict(length=4097), dict(length='1'), dict(path=1), dict(extra=True))]
    replies = [
        batch(0, *(('read_file', args) for args in invalid)),
        batch(1, ('write_file', dict(path=read['path'], content='éx', overwrite=False)),
              ('read_file', read), ('read_file', dict(read, length=1)), ('read_file', dict(read, offset=4))),
        batch(2, ('edit_file', dict(path=read['path'], old_text='é', new_text='done'))),
        batch(3, ('read_file', dict(read, offset=3, length=2))),
        dict(role='assistant', content='done')]
    control = None
    for client in STUDIES[stage]:
        if not client.startswith('mu'):
            continue
        requests, row = paired_trial(stage, client, replies)
        assert row['outcomes'] == ['invalid'] * 8 + ['replaced', 'ok', 'read_utf8', 'read_offset', 'replaced', 'ok']
        assert row['validated'] == row['authorized'] == row['executed'] == 6
        record = trial(row)
        shapes = row['events'][0]['read_shapes']
        assert shapes == ['absolute_path', 'path_component', 'offset_range', 'offset_type',
                          'length_range', 'length_type', 'path_type', 'fields']
        assert all(record['invalid_read_' + shape] == 1 for shape in shapes)
        assert record['read_observations'] == 12 and record['read_failures'] == 2
        assert record['first_read_invalid'] == record['read_invalid_turns'] == record['read_next_ok'] == 1
        assert record['write_replacements'] == 1 and record['replacements'] == 2
        assert record['reward'] == 0 and len(requests) == 5
        assert json.loads(json.loads(requests[-1]['messages'][-1]['content'])['output'])['content'] == 'ex'
        for packet in requests:
            remove_hints(packet, client)
        if control is None:
            control = requests
        else:
            assert requests == control
        print(client, 'five paired read requests OK, request bytes', [e['request_bytes'] for e in row['events']])


def check_extra():
    """Exercise the separate process and discovery hints without a paid schedule."""
    replies = [batch(0, ('run_process', dict(cwd='.', argv=['mkdir', 'src'])),
                     ('write_file', dict(path='src/note.txt', content='literal.*', overwrite=False))),
               batch(1, ('run_process', dict(cwd='.', argv=['true'])),
                     ('find_paths', dict(directory='src', pattern='**/*.txt')),
                     ('search_text', dict(directory='src', file_pattern='*', query='literal.*'))),
               batch(2, ('run_process', dict(cwd='./', argv=['true'])),
                     ('find_paths', dict(directory='.hidden', pattern='*')),
                     ('search_text', dict(directory='.', file_pattern='*', query='x\ny'))),
               dict(role='assistant', content='done')]
    control = None
    for client in ('mu-worker', 'mu-extra'):
        *requests, row = exercise('build/' + client, replies, mode='--search')
        assert row['outcomes'] == ['ok', 'replaced', 'ok', 'ok', 'ok', 'invalid', 'invalid', 'invalid']
        results = [json.loads(m['content']) for m in requests[2]['messages'] if m['role'] == 'tool']
        assert len(results) == 5
        for result in results[3:]:
            assert json.loads(result['output'])['matches'][0]['path'] == 'src/note.txt'
        events = replay('mu-search-on', requests, replies)
        for packet in requests:
            remove_hints(packet, client)
        if control is None:
            control = requests
        else:
            assert requests == control
        print(client, 'four paired requests with search OK, request bytes', [e['request_bytes'] for e in events])


def check_argv():
    """A field hint changes no command, quoting rule, validation or failure result."""
    from runner import argument_issue
    text = 'a"b\\c\nd'
    valid = actions(1, ['printf', '%s', text])
    raw = valid[0]['tool_calls'][0]['function']['arguments']
    control = None
    for client in ('mu-worker', 'mu-argv'):
        *packets, row = exercise('build/' + client, valid + [dict(role='assistant', content='done')])
        assert row['outcomes'] == ['ok'] and len(packets) == 2
        reply = json.loads(packets[1]['messages'][-1]['content'])
        assert json.loads(reply['output'])['stdout'] == text.replace('\\', '\\\\')
        for packet in packets:
            remove_hints(packet, client)
        if control is None:
            control = packets
        else:
            assert packets == control
        # Removing a comma or an escape changes the JSON, not just its spelling.
        for old, new, issue in (('", "', '""', 'delimiter'), (r'\"', '"', 'delimiter'),
                                (r'\\c', r'\c', 'escape'), (r'\n', '\n', 'control')):
            broken = raw.replace(old, new, 1)
            assert argument_issue(broken) == issue
            bad = actions(1, ['printf'])
            bad[0]['tool_calls'][0]['function']['arguments'] = broken
            request, rejected = exercise('build/' + client, bad, expected_exit=1)
            assert rejected['chat_error'] == 'arguments' and rejected['executed'] == rejected['observations'] == 0
            remove_hints(request, client)
            assert request == control[0]
        print(client, 'one exact argv and four pre-execution rejections OK')


def check_verification():
    """A successful display of a bounded prefix cannot establish file equality."""
    prefix = 'a' * 2048
    for last in ('x', 'y'):
        replies = [batch(0, ('write_file', dict(path='expected', content=prefix + 'x', overwrite=False)),
                         ('write_file', dict(path='actual', content=prefix + last, overwrite=False))),
                   batch(1, ('run_process', dict(cwd='.', argv=['cat', 'actual'])),
                         ('run_process', dict(cwd='.', argv=['cmp', 'expected', 'actual']))),
                   dict(role='assistant', content='done')]
        control = None
        for client in ('mu-worker', 'mu-check'):
            *packets, row = exercise('build/' + client, replies)
            assert row['outcomes'] == ['replaced', 'replaced', 'ok', 'ok' if last == 'x' else 'exit_nonzero']
            display, check = [json.loads(json.loads(m['content'])['output']) for m in packets[-1]['messages'][-2:]]
            assert display['stdout'] == prefix and display['stdout_truncated'] and display['exit_code'] == 0
            assert check['exit_code'] == int(last != 'x') and bool(check['stdout']) == (last != 'x')
            assert row['truncated'] == 1 and row['nonzero'] == check['exit_code']
            events = replay(client, packets, replies)
            for packet in packets:
                remove_hints(packet, client)
            if control is None:
                control = packets, row
            else:
                assert (packets, row) == control
            print(client, 'cat 0, cmp', check['exit_code'], 'request bytes', [e['request_bytes'] for e in events])


def reminder_dialog(worker, initial, argv):
    """Let the actual process result decide whether the final reply edits the file."""
    requests, replies = [], []
    for turn in range(1, 21):
        packet = json.loads(worker.stdout.readline())
        requests.append(packet)
        if turn == 1:
            reply = batch(turn, ('write_file', dict(path='answer', content=initial, overwrite=False)))
        elif turn < 19:
            reply = batch(turn, ('read_file', dict(path='answer', offset=0, length=4)))
        elif turn == 19:
            reply = batch(turn, ('run_process', dict(argv=argv, cwd='.')))
        else:
            observed = json.loads(packet['messages'][-1]['content'])
            failed = json.loads(observed['output'])['exit_code'] != 0
            reply = (batch(turn, ('edit_file', dict(path='answer', old_text='FAIL', new_text='PASS')))
                     if failed else dict(role='assistant', content='Check exited zero'))
        replies.append(reply)
        worker.stdin.write(serialize([reply]))
        worker.stdin.flush()
    row = json.loads(worker.stdout.readline())
    assert worker.wait(timeout=10) == int(failed) and not worker.stdout.read()
    assert row['dispatches'] == row['dispatch_limit'] == 20 and not row['summary_dispatches']
    assert row['outcomes'] == ['replaced'] + ['ok'] * 17 + (['exit_nonzero', 'replaced'] if failed else ['ok']), row
    assert row['authorized'] == row['executed'] == row['observations'] == 19 + int(failed)
    assert row['steps'] == (41 if failed else 39) and not row['cleanup_failed']
    assert row['session_error'] == (3 if failed else 0) and row['finish'] == (-1 if failed else 0)
    echoed = sum(m['role'] == 'tool' for m in requests[-1]['messages'])
    assert row['observations'] - echoed == int(failed) and not row['observation_missing']
    return requests, replies, row


def check_reminder():
    """Compare every packet, then score actual file bytes after worker exit."""
    from report import trial
    from runner import REMINDER, STUDIES, mu_stop, tasks_for, worker_command
    from tool_hints import HINTS
    (task, checksum), = tasks_for('reminder').items()
    verify = ['grep', '-qx', 'PASS', 'answer']
    for initial, argv, expected in [('FAIL', verify, True), ('PASS', verify, True), ('FAIL', ['cat', 'answer'], False)]:
        for client in STUDIES['reminder']:
            name, flags = worker_command(client)
            assert not flags
            with worker_container('build/' + name) as ident, tempfile.TemporaryDirectory() as directory:
                with subprocess.Popen(['timeout', '60', 'docker', 'start', '-ai', ident], text=True,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE) as worker:
                    packets, replies, row = reminder_dialog(worker, initial, argv)
                output = Path(directory) / 'answer'
                subprocess.run(['docker', 'cp', ident + ':/tmp/answer', str(output)], check=True)
                assert (output.read_bytes() == b'PASS') == expected
            assert row['nonzero'] == int(initial == 'FAIL' and argv == verify)
            record = trial(dict(row, task=task, checksum=checksum, client=client, study='reminder',
                                events=replay(client, packets, replies), sample=1, seconds=1, agent_ms=1000,
                                stop=mu_stop(row), error=None, reward=int(expected)))
            assert record['unreturned_observations'] == row['nonzero']
            assert record['reminders'] == int(client == 'mu-reminder')
            if name == 'mu-worker':
                control = packets, row
                process = packets[0]['tools'][-1]['function']
                assert process['name'] == 'run_process'
                assert process['parameters']['properties']['argv']['description'] == HINTS['mu-check']['run_process']['argv']
                assert REMINDER not in json.dumps(packets)
            else:
                system = packets[18]['messages'][0]
                assert system['role'] == 'system' and system['content'].endswith(REMINDER)
                system['content'] = system['content'][:-len(REMINDER)]
                assert (packets, row) == control
        print('Reminder only on request 19,', initial, argv[0], 'verified', expected)


def check_batch():
    """One extra instruction must not change atomic rejection or split calls inside the Host."""
    from runner import CHAT_MAX_ACTIONS as limit
    hint = f'Use at most {limit} tool calls per reply. Wait for results before requesting more. '
    content = 'abcdefghijklmnopqrstuvwxy'  # Largest observed oversize batch: 25 reads.
    calls = [('read_file', dict(path='note', offset=i, length=1)) for i in range(len(content))]
    write = batch(0, ('write_file', dict(path='note', content=content, overwrite=False)))
    split = [batch(i+1, *calls[i:i+limit]) for i in range(0, len(calls), limit)]
    for oversize in (True, False):
        replies = ([batch(0, *calls[:limit+1])] if oversize else
                   [write, *split, dict(role='assistant', content='done')])
        control = None
        for binary in ('build/mu-worker', 'build/mu-batch'):
            *requests, result = exercise(binary, replies, int(oversize))
            if oversize:
                assert result['chat_error'] == 'action_limit' and len(requests) == 1
                assert result['proposed'] == result['executed'] == result['observations'] == 0
            else:
                assert result['chat_error'] == 'none' and len(requests) == len(replies)
                assert result['outcomes'] == ['replaced'] + ['ok'] * len(calls)
                results = [json.loads(m['content']) for m in requests[-1]['messages'] if m['role'] == 'tool']
                assert ''.join(json.loads(r['output'])['content'] for r in results[1:]) == content
            if control is None:
                control = requests
                continue
            for packet in requests:
                system = packet['messages'][0]
                assert system['role'] == 'system' and system['content'].count(hint) == 1
                system['content'] = system['content'].replace(hint, '')
            assert requests == control
    print('Batch hint only, oversize rejected, split reads match OK')


def check_progress():
    """The guided worker may change one part of the system message, never tool behavior."""
    from report import trial
    from runner import PROGRESS_PAIR
    invalid = ('write_file', dict(path='note', content='private-value'))
    write = ('write_file', dict(invalid[1], overwrite=False))
    test = ('run_process', dict(cwd='.', argv=['grep', '-q', 'done', 'note']))
    replies = [batch(0, invalid), batch(1, write), batch(2, test),
               batch(3, ('edit_file', dict(path='note', old_text='private-value', new_text='done'))),
               batch(4, test), dict(role='assistant', content='done')]
    control = None
    for client in (*PROGRESS_PAIR, 'mu-original'):
        requests, row = paired_trial('progress', client, replies)
        assert len(requests) == 6 and row['stop'] == 'complete' and row['observations'] == 5
        assert row['tool_errors'] == 2 and row['denied'] == 0
        record = trial(row)
        if client == 'mu-original':
            assert 'steps' not in record and 'replacements' not in record
            continue
        assert row['outcomes'] == ['invalid', 'replaced', 'exit_nonzero', 'replaced', 'ok']
        assert record['invalid_write_missing_overwrite'] == 1
        assert record['first_replacement'] == 2 and record['last_replacement'] == 4
        assert record['rerun_ok'] == 1 and record['reward'] == 0
        if control is None:
            control = requests
            continue
        for packet in requests:
            message = packet['messages'][0]
            assert message['role'] == 'system'
            text = message['content']
            start = text.index('For implementation tasks,')
            end = text.index('A mu_context_projection', start)
            message['content'] = text[:start] + text[end:]
        assert requests == control
    print('Original worker and six paired requests with real edits and checks OK')


def check_output():
    from runner import Meter, STUDIES, worker_command
    replies = actions(1, ['pwd']) + [dict(role='assistant', content='done')]
    controls = []
    for client, limit in zip(STUDIES['output'], (16384, 32768)):
        worker, args = worker_command(client)
        assert worker == 'mu-worker' and not args
        *requests, row = exercise('build/' + worker, replies)
        assert row['dispatch_limit'] == 20 and row['dispatches'] == 2
        bodies = []
        responses = iter(serialize(replies).encode().splitlines())
        def post(data):
            packet = json.loads(data)
            assert packet.pop('max_tokens') == limit
            bodies.append(packet)
            return 200, next(responses)
        meter = Meter(post, client)
        for request in requests:
            assert meter.request(request) is not None
        assert len(bodies) == 2 and all(e['max_tokens'] == limit for e in meter.events)
        controls.append(bodies)
    assert controls[0] == controls[1]
    print('Only upstream max_tokens differs OK')


def check_search():
    from runner import STUDIES, worker_command
    replies = [batch(0, ('write_file', dict(path='note.txt', content='needle', overwrite=False))),
               batch(1, ('find_paths', dict(directory='.', pattern='*.txt')),
                     ('search_text', dict(directory='.', file_pattern='*', query='needle'))),
               dict(role='assistant', content='done')]
    controls = []
    for client in STUDIES['search']:
        worker, args = worker_command(client)
        *requests, row = exercise('build/' + worker, replies, mode=args[0] if args else None)
        assert len(replay(client, requests, replies)) == 3
        results = [json.loads(m['content']) for m in requests[-1]['messages'][-2:]]
        if client == 'mu-search-on':
            assert row['executed'] == 3 and not row['tool_errors']
            assert all(r['status'] == 'ok' and json.loads(r['output'])['matches'][0]['path'] == 'note.txt'
                       for r in results)
            for packet in requests:
                assert [t['function']['name'] for t in packet['tools'][4:]] == ['find_paths', 'search_text']
                del packet['tools'][4:]
        else:
            assert row['executed'] == 1 and row['invalid'] == 2
            assert all(r['status'] == 'error' for r in results)
        controls.append(requests[:2])
    assert controls[0] == controls[1]
    print('Only discovery declarations differ before first search OK')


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
    if sys.argv[1] in ('long', 'scripts'):
        check_scripts()
        if sys.argv[1] == 'scripts':
            sys.exit(0)
        for probe in (check_search_ranges, check_edit_preview, check_file_failures, check_lookup_effects,
                      check_stream_budget):
            probe('build/mu-worker')
            if len(sys.argv) == 3:
                probe(sys.argv[2], baseline=True)
        for mode in ('--long', '--checkpoint'):
            check_continuation(mode)
        for mode in LONG_MODES:
            check_long_arguments(mode)
        check_long_prefix()
        sys.exit(0)
    control = check(Path('build/mu-worker'), 'run_process')
    if sys.argv[1] in ('output', 'position', 'search'):
        check_feedback()
    if sys.argv[1] in ('reading', 'parity'):
        check_reading(sys.argv[1])
    elif sys.argv[1] in ('extra', 'compressor'):
        if sys.argv[1] == 'extra':
            check_extra()
            check_argv()
        check_verification()
    elif sys.argv[1] == 'reminder':
        check_reminder()
    elif sys.argv[1] == 'batch':
        check_batch()
    elif sys.argv[1] == 'path':
        check_path()
    elif sys.argv[1] == 'progress':
        check_progress()
    elif sys.argv[1] == 'output':
        check_output()
    elif sys.argv[1] == 'search':
        check_search()
    elif sys.argv[1] == 'command':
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
