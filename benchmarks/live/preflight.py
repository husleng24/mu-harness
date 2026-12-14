"""Run the exact production benchmark transport without credentials or writes."""
import json
import os

from runner import AGENTS, run_trial


def synthetic(payload):
    request = json.loads(payload)
    results = [m['content'] for m in request['messages'] if m['role'] == 'tool']
    message = dict(role='assistant', content=None, reasoning_content='Check working directory.')
    if not results:
        if any(t['function']['name'] == 'run_process' for t in request['tools']):
            name, args = 'run_process', {'argv': ['pwd'], 'cwd': '.'}
        else:
            name, args = 'bash', {'command': 'pwd'}
        message['tool_calls'] = [dict(id='call_0', type='function',
                                      function=dict(name=name, arguments=json.dumps(args)))]
    elif len(results) == 1 and '/app' in str(results[0]):
        message['content'] = 'Working directory confirmed.'
    else:
        raise ValueError('unexpected tool feedback')
    choice = dict(index=0, message=message, finish_reason='stop' if results else 'tool_calls')
    return 200, json.dumps(dict(id='fixture', created=1, model='deepseek-flash',
                                object='chat.completion', choices=[choice])).encode()


if __name__ == '__main__':
    if 'BENCH_MODEL_API_KEY' in os.environ:
        raise SystemExit('Preflight must be credential-free.')
    for client in AGENTS:
        row = run_trial('cancel-async-tasks', 0, client, synthetic)
        print(json.dumps(row), flush=True)
        if (row['reward'] != 0 or row['error'] or row['stop'] != 'complete' or len(row['events']) != 2
                or row['events'][-1]['reasoning_replays'] != 1 or row['events'][-1]['observations'] != 1):
            raise SystemExit('Do not start inference: preflight failed.')
