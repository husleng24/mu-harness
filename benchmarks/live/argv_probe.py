"""Compare one argv description on a single local generation and its real process output."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

from check_worker import worker_container
from tool_hints import HINTS

CASES = {
    'plain': ('red', 'blue'),
    'separators': ('x,y', 'a b', 'c'),
    'quotes': ('say "hello"', '""'),
    'backslashes': (r'C:\work\unit\new', r'\q'),
    'objects': ('{"x":[1,2]}', '[a,b]', '}, {'),
    'newline': ('before\nafter',),
    'literal': (r'one\ntwo', r'log\tend', r'\\'),
    'mixed': ('a"b\\c\nd', 'tail\\', 'x,y'),
}
TASK = ("Use run_process exactly once with cwd . to run printf directly, with the format <%s> "
        "followed by one argument per <arg> block below, in order. Pass the contents literally, "
        "without the tags. Do not use a shell.\n")


def exact(calls, values):
    """The template decoder has already rejected malformed or duplicate JSON keys."""
    if len(calls) != 1 or calls[0]['type'] != 'function':
        return False
    fn = calls[0]['function']
    return fn['name'] == 'run_process' and json.loads(fn['arguments']) == dict(cwd='.', argv=['printf', '<%s>', *values])


def trial(reader, values, hint):
    from check_long import reply
    from local_agent import MODEL, predict

    task = TASK + '\n'.join(f'<arg>{v}</arg>' for v in values)
    with worker_container('build/mu-worker', '--long', task=task, model=MODEL) as container, \
            subprocess.Popen(['docker', 'start', '-ai', container], text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        raw = proc.stdout.readline()
        packet = json.loads(raw)
        process, = (t['function'] for t in packet['tools'] if t['function']['name'] == 'run_process')
        argv = process['parameters']['properties']['argv']
        if argv['description'] != HINTS['mu-check']['run_process']['argv']:
            raise ValueError('unexpected control description')
        if hint:
            argv['description'] += ' ' + HINTS['mu-argv']['run_process']['argv']
        reader[0].reset()
        answer, row = predict(reader, packet, 0)
        calls = answer['choices'][0]['message'].get('tool_calls', []) if answer else []
        matched = exact(calls, values)
        if matched:
            proc.stdin.write(json.dumps(answer) + '\n')
            proc.stdin.flush()
            last = json.loads(proc.stdout.readline())['messages'][-1]
            observation = json.loads(last['content'])
            output = json.loads(observation['output'])
            # The process adapter doubles backslashes in its escaped-byte representation.
            expected = ''.join(f'<{v}>' for v in values).replace('\\', '\\\\')
            if (last['role'] != 'tool' or observation['status'] != 'ok' or output['exit_code'] != 0
                    or output['output_incomplete'] or output['stdout_truncated'] or output['stderr_truncated']
                    or output['stdout'] != expected or output['stderr']):
                raise ValueError('process failed to preserve the arguments')
        # Finish synthetically only after inspecting the actual observation.
        # EOF stops the transport when the candidate does not match.
        final, _ = proc.communicate(reply(1, None) if matched else '', timeout=15)
        counts = json.loads(final)
        if (proc.returncode != int(not matched) or counts['dispatches'] != 1 + matched
                or counts['executed'] != int(matched) or counts['outcomes'] != ['ok'] * matched
                or counts['chat_error'] != ('none' if matched else 'transport')):
            raise ValueError('unexpected action or worker termination')
        return dict(row, hint=hint, exact=matched, executed=counts['executed'],
                    base=hashlib.sha256(raw.encode()).hexdigest())


def main():
    from agent import load_reader
    from local_agent import CONTEXT, MODEL

    reader = load_reader(Path(os.environ['MU_LOCAL_GGUF']), CONTEXT)
    if reader[1] != MODEL:
        raise ValueError('unexpected local model')
    with Path('results/arguments.jsonl').open('x') as out:
        for i, (case, values) in enumerate(CASES.items()):
            a, b = (trial(reader, values, hint) for hint in ((True, False) if i % 2 else (False, True)))
            if a['base'] != b['base'] or a['prompt'] == b['prompt']:
                raise ValueError('different worker inputs or no change to the model prompt')
            for row in (a, b):
                print(json.dumps(dict(row, case=case, model=MODEL)), file=out, flush=True)
                print(case, row['hint'], row['exact'], row.get('issue'), flush=True)


if __name__ == '__main__':
    main()
