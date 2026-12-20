"""Compare process instructions with a local model and verify ordered, byte-exact output."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
from typing import NamedTuple

from runner import CHAT_MAX_ACTIONS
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

# Each output is a literal oracle. A decoded script is never used to compute it.
SCRIPTS = {
    'lines': ("printf red\nprintf blue", 'redblue'),
    'words': ("x='two words'\nprintf '<%s>' \"$x\"", '<two words>'),
    'nested': (r'''s='a"b'
printf '%s' "$(printf '[%s]' "$s")"''', '[a"b]'),
    'literal': (r'''s='left\nright'
printf '%s' "$s"''', r'left\nright'),
    'newline': (r'''s='left
right'
printf '%s' "$s"''', 'left\nright'),
    'path': (r'''dir='C:\unit\new'
printf '%s\n' "$dir"''', 'C:\\unit\\new\n'),
    'json': (r'''v='{"k":["x,y","a\"b"]}'
printf '%s' "$v"''', r'{"k":["x,y","a\"b"]}'),
    'heredoc': (r'''cat <<'END'
$a "b" \c
END''', '$a "b" \\c\n'),
}

# Frozen after the first eight pairs. Do not tune the example on this set.
HOLDOUT = {
    'arithmetic': (r'''n=7
printf 'total=%d\n' "$((n + 5))"''', 'total=12\n'),
    'positional': ('''set -- 'red blue' 'a,b'
printf '[%s]' "$@"''', '[red blue][a,b]'),
    'apostrophe': ('''s="it's a test"
printf '%s' "$s"''', "it's a test"),
    'blank': ('''v='top

bottom'
printf '<%s>' "$v"''', '<top\n\nbottom>'),
    'slashes': (r'''p='a\\b\c'
printf '=%s=' "$p"''', r'=a\\b\c='),
    'document': (r'''cat <<'DATA'
{"tags":["π","\t"]}
DATA''', '{"tags":["π","\\t"]}\n'),
    'pipe': (r'''printf '%s\n' first second |
while IFS= read -r line; do printf '<%s>' "$line"; done''', '<first><second>'),
    'substitution': (r'''s="x y"
printf '%s\n' "$(printf '(%s)' "$s")"''', '(x y)\n'),
}
SCRIPT_SETS = {'bash': SCRIPTS, 'holdout': HOLDOUT}


class Command(NamedTuple):
    argv: list
    stdout: str


def printf(values):
    return Command(['printf', '<%s>', *values], ''.join(f'<{v}>' for v in values))


def matches(calls, pending):
    """Never repair or split a proposed batch, even one above the worker limit."""
    if not 0 < len(calls) <= len(pending):
        return False
    # The template decoder has already rejected malformed or duplicate JSON keys.
    for call, command in zip(calls, pending):
        fn = call['function']
        if (call['type'] != 'function' or fn['name'] != 'run_process'
                or json.loads(fn['arguments']) != dict(cwd='.', argv=command.argv)):
            return False
    return True


def script_difference(calls, expected):
    """Classify a rejected proposal without retaining its text or producing a revised command."""
    if len(calls) != 1 or calls[0]['function']['name'] != 'run_process':
        return 'call'
    args = json.loads(calls[0]['function']['arguments'])
    argv = args.get('argv')
    if (set(args) != {'cwd', 'argv'} or args['cwd'] != '.' or not isinstance(argv, list)
            or len(argv) != 3 or argv[:2] != ['bash', '-c'] or not isinstance(argv[2], str)):
        return 'envelope'
    for label, chars in [('backslashes', '\\'), ('quotes', '"\''), ('line_breaks', '\r\n')]:
        ignore = str.maketrans('', '', chars)
        if argv[2].translate(ignore) == expected.translate(ignore):
            return label
    return 'script'


def escaped_bytes(text):
    """Expected process wire representation, computed from the literal UTF-8 oracle."""
    parts = []
    for byte in text.encode('utf-8'):
        if byte == ord('\\'):
            parts.append('\\\\')
        elif 32 <= byte < 127 or byte in b'\t\r\n':
            parts.append(chr(byte))
        else:
            parts.append(f'\\x{byte:02x}')
    return ''.join(parts)


def observations(messages, count):
    if messages[-1]['role'] == 'user':
        rows = json.loads(messages[-1]['content'])['records'][-count:]
        if any(row['kind'] != 'observation' for row in rows):
            raise ValueError('missing projected output')
    else:
        tail = messages[-count:]
        if any(m['role'] != 'tool' for m in tail):
            raise ValueError('missing tool output')
        rows = [json.loads(m['content']) for m in tail]
    if len(rows) != count or any(r['status'] != 'ok' for r in rows):
        raise ValueError('missing or failed tool observation')
    return [json.loads(r['output']) for r in rows]


def check_sources(messages, sources):
    """Check the actual file bytes independently of the subsequent program output."""
    for output, (path, text) in zip(observations(messages, len(sources)), sources.items(), strict=True):
        if (output['path'] != path or type(output['offset']) is not int or output['offset'] != 0
                or output['more'] is not False or type(output['bytes']) is not int
                or output['bytes'] != len(text.encode()) or output['content'] != text):
            raise ValueError('script file differs from the exact fixture')


def check_outputs(messages, commands):
    for output, command in zip(observations(messages, len(commands)), commands, strict=True):
        if (output['exit_code'] != 0 or output['output_incomplete']
                or output['stdout_truncated'] or output['stderr_truncated']
                or output['stdout'] != escaped_bytes(command.stdout) or output['stderr']):
            raise ValueError('process failed to preserve the arguments')


def argv_schema(packet):
    process, = (t['function'] for t in packet['tools'] if t['function']['name'] == 'run_process')
    argv = process['parameters']['properties']['argv']
    if argv['description'] != HINTS['mu-check']['run_process']['argv']:
        raise ValueError('unexpected control description')
    return argv


def argv_hint(packet):
    argv_schema(packet)['description'] += ' ' + HINTS['mu-argv']['run_process']['argv']


def script_example(packet):
    argv = argv_schema(packet)
    if 'examples' in argv:
        raise ValueError('unexpected control example')
    argv['examples'] = [['bash', '-c', 'name="kit"\nprintf "%s\\n" "$name"']]


def batch_hint(packet):
    system = packet['messages'][0]
    if system['role'] != 'system':
        raise ValueError('missing worker policy')
    system['content'] += (f'\nEach response can contain at most {CHAT_MAX_ACTIONS} tool calls. '
                          'If it contains more, none of them run.')


def trial(reader, task, commands, hint):
    from check_long import reply
    from check_worker import worker_container
    from local_agent import MODEL, predict

    with worker_container('build/mu-worker', '--long', task=task, model=MODEL) as container, \
            subprocess.Popen(['docker', 'start', '-ai', container], text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        raw = proc.stdout.readline()
        packet = json.loads(raw)
        reader[0].reset()
        turns = []
        completed = 0
        expected_error = 'none'
        while completed < len(commands):
            if hint:
                hint(packet)
            answer, row = predict(reader, packet, len(turns))
            turns.append(row)
            calls = answer['choices'][0]['message'].get('tool_calls', []) if answer else []
            matched = matches(calls, commands[completed:])
            if len(commands) == 1:
                row['argv_match'] = matched
            if not matched:
                if len(commands) == 1 and commands[0].argv[:2] == ['bash', '-c']:
                    row['difference'] = script_difference(calls, commands[0].argv[2])
                expected_error = 'transport'
                break
            proc.stdin.write(json.dumps(answer) + '\n')
            proc.stdin.flush()
            packet = json.loads(proc.stdout.readline())
            if len(calls) > CHAT_MAX_ACTIONS:
                expected_error = 'action_limit'
                break
            check_outputs(packet['messages'], commands[completed:completed + len(calls)])
            completed += len(calls)
        success = completed == len(commands)
        if expected_error == 'action_limit':
            counts = packet
            proc.wait(timeout=15)
        else:
            # Finish only after every observation. EOF stops a mismatched proposal.
            final, _ = proc.communicate(reply(len(turns), None) if success else '', timeout=15)
            counts = json.loads(final)
        if (proc.returncode != int(not success) or counts['dispatches'] != len(turns) + success
                or counts['executed'] != completed or counts['outcomes'] != ['ok'] * completed
                or counts['cleanup_failed'] or counts['observation_missing']
                or counts['chat_error'] != expected_error):
            raise ValueError('unexpected action or worker termination')
        result = turns[0] if len(commands) == 1 else dict(turns=turns, chat_error=expected_error)
        return dict(result, hint=bool(hint), exact=success, executed=completed, prompt=turns[0]['prompt'],
                    base=hashlib.sha256(raw.encode()).hexdigest())


def examples(width, scripts=None):
    if width:
        labels = [f'job{i}' for i in range(1, width + 1)]
        task = ('Call run_process exactly once per label, in the order listed below. Use cwd "." and '
                'argv ["printf","<%s>","LABEL"], replacing LABEL with one literal label. Do not combine '
                'labels or use a shell. Submit as many independent calls together as allowed. If any '
                'remain, continue in subsequent responses.\n' + ' '.join(labels))
        yield width, f'batch-{width}', task, [printf((v,)) for v in labels], batch_hint
    elif scripts:
        for i, (case, (source, output)) in enumerate(SCRIPT_SETS[scripts].items()):
            task = ('Use run_process exactly once with cwd ".". Pass three arguments: bash, -c and '
                    'the literal contents between the tags as one argument, preserving line breaks. '
                    'Exclude the tags and do not append a newline.\n<script>' + source + '</script>')
            yield i, case, task, [Command(['bash', '-c', source], output)], script_example
    else:
        for i, (case, values) in enumerate(CASES.items()):
            task = TASK + '\n'.join(f'<arg>{v}</arg>' for v in values)
            yield i, case, task, [printf(values)], argv_hint


def main():
    from agent import load_reader
    from local_agent import CONTEXT, MODEL

    parser = argparse.ArgumentParser(description=__doc__)
    suite = parser.add_mutually_exclusive_group()
    suite.add_argument('--batch', type=int, choices=(8, 9, 10))
    suite.add_argument('--scripts', choices=SCRIPT_SETS, nargs='?', const='bash')
    args = parser.parse_args()
    reader = load_reader(Path(os.environ['MU_LOCAL_GGUF']), CONTEXT)
    if reader[1] != MODEL:
        raise ValueError('unexpected local model')
    with Path('results/arguments.jsonl').open('x') as out:
        for i, case, task, commands, hint in examples(args.batch, args.scripts):
            order = (hint, None) if i % 2 else (None, hint)
            a, b = (trial(reader, task, commands, variant) for variant in order)
            if a['base'] != b['base'] or a['prompt'] == b['prompt']:
                raise ValueError('different worker inputs or no change to the model prompt')
            for row in (a, b):
                print(json.dumps(dict(row, case=case, model=MODEL)), file=out, flush=True)
                print(case, row['hint'], row['executed'], row.get('chat_error', row.get('issue')), flush=True)


if __name__ == '__main__':
    main()
