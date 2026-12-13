"""Exercise the actual compiled worker with fixture responses and no credentials."""
import json
import os
from pathlib import Path
import subprocess
import sys


def check(binary, command, cap=2048):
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
    replies = ''.join(json.dumps(dict(id=f'fixture_{i}', choices=[dict(index=0, message=m,
                       finish_reason='stop' if i else 'tool_calls')])) + '\n' for i, m in enumerate(messages))
    ident = subprocess.check_output(['docker', 'create', '--network', 'none', '-i', '-w', '/tmp',
                                     'ubuntu:24.04', '/tmp/worker', '--isolated-harbor', 'fixture', 'probe'], text=True).strip()
    try:
        subprocess.run(['docker', 'cp', str(binary), ident + ':/tmp/worker'], check=True)
        output = subprocess.check_output(['docker', 'start', '-ai', ident], input=replies, text=True, timeout=60)
    finally:
        subprocess.run(['docker', 'rm', '-f', ident], check=True, stdout=subprocess.DEVNULL)
    first, second, summary = map(json.loads, output.splitlines())
    assert [t['function']['name'] for t in first['tools']] == ['read_file', 'write_file', 'edit_file', command]
    assert second['messages'][-5] == messages[0]
    observations = [json.loads(m['content']) for m in second['messages'][-4:]]
    actual = json.loads(observations[0]['output'])
    assert actual['exit_code'] == 7 and actual['stdout'] == 'a b'
    assert actual['stderr_truncated'] and len(actual['stderr']) == cap
    assert all(m['status'] == 'error' for m in observations)
    assert all(m['output'] == 'invalid tool or arguments' for m in observations[1:])
    assert summary['finish'] == 0 and summary['observations'] == summary['tool_errors'] == 4
    assert summary['invalid'] == 3 and summary['truncated'] == summary['nonzero'] == 1 and not summary['denied']
    print(binary, command, 'OK')
    return first


if __name__ == '__main__':
    if 'BENCH_MODEL_API_KEY' in os.environ or not __debug__:
        raise SystemExit('Preflight requires assertions and no API key.')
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
