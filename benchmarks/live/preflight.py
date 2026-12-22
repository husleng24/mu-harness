"""Run the exact production benchmark transport without credentials or writes."""
import json
import os

from runner import AGENTS, STUDIES, run_trial, tasks_for


def synthetic_responses(request):
    results = [m['output'] for m in request['input'] if m['type'] == 'function_call_output']
    if not results:
        item = dict(type='function_call', id='fc_0', call_id='call_0', name='exec_command',
                    status='completed', arguments=json.dumps(dict(cmd='pwd')))
    elif len(results) == 1 and 'Process exited with code 0' in str(results[0]) and '/app' in str(results[0]):
        item = dict(type='message', id='msg_1', role='assistant', status='completed',
                    content=[dict(type='output_text', text='Working directory confirmed.')])
    else:
        raise ValueError('unexpected Codex tool feedback')
    reasoning = dict(type='reasoning', id=f'rs_{len(results)}', summary=[],
                     content=[dict(type='reasoning_text', text='Check working directory.')])
    usage = dict(input_tokens=10, output_tokens=5, total_tokens=15, input_tokens_details={'cached_tokens': 0})
    return 200, json.dumps(dict(id=f'resp_{len(results)}', model='deepseek-flash', status='completed',
                                object='response', output=[reasoning, item], usage=usage)).encode()


def synthetic(payload):
    request = json.loads(payload)
    if 'input' in request:
        return synthetic_responses(request)
    results = [m['content'] for m in request['messages'] if m['role'] == 'tool']
    message = dict(role='assistant', content=None, reasoning_content='Check working directory.')
    if not results:
        bash, = [t['function'] for t in request['tools'] if t['function']['name'] == 'bash']
        name, args = 'bash', {'command': 'pwd'}
        if 'cwd' in bash.get('parameters', {}).get('properties', {}):
            args['cwd'] = '.'
        message['tool_calls'] = [dict(id='call_0', type='function',
                                      function=dict(name=name, arguments=json.dumps(args)))]
    elif len(results) == 1 and '/app' in str(results[0]):
        message['content'] = 'Working directory confirmed.'
    else:
        raise ValueError('unexpected tool feedback')
    choice = dict(index=0, message=message, finish_reason='stop' if results else 'tool_calls')
    usage = dict(prompt_tokens=10, completion_tokens=5, total_tokens=15,
                 prompt_cache_hit_tokens=0, prompt_cache_miss_tokens=10)
    return 200, json.dumps(dict(id='fixture', created=1, model='deepseek-flash', usage=usage,
                                object='chat.completion', choices=[choice])).encode()


if __name__ == '__main__':
    if 'BENCH_MODEL_API_KEY' in os.environ or not __debug__:
        raise SystemExit('Preflight must be credential-free.')
    stage = os.environ.get('STAGE')
    measured = stage in ('progress', 'path', 'reading', 'parity', 'compressor', 'reminder')
    for client in STUDIES[stage] if measured else AGENTS:
        row = run_trial(next(iter(tasks_for(stage))), 0, client, synthetic)
        print(json.dumps(row), flush=True)
        if (row['reward'] != 0 or row['error'] or row['stop'] != 'complete' or len(row['events']) != 2
                or row['events'][-1]['reasoning_replays'] != 1 or row['events'][-1]['observations'] != 1):
            raise SystemExit('Do not start inference: preflight failed.')
        if measured:
            from report import trial
            # The credential-free replies have synthetic usage, independent of the run date.
            trial(dict(row, study=stage, events=[dict(e, utc=1797091200) for e in row['events']]))
