"""Offline R39 capacity control through the real CLI peer with synthetic Chat transport."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

from diagnose import CAPACITY, analyze, compare, digest, require
from verify_goal import canonical, object_digest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'decision'))
from agent import interact
from chat_budget import chat_line, propose

PAGE = 4096
TASK = ('Read sample in order using batches of up to eight 4096-byte pages. '
        'Return only the first line of the final page.')


def parse_log(text):
    turns = []
    for line in text.splitlines():
        if not line.strip():
            continue
        event, *fields = line.split()
        if event not in ('decision', 'proposed', 'observation'):
            continue
        row = {k: int(v) for k, v in (x.split('=', 1) for x in fields)}
        if event == 'decision':
            turns.append(dict(request=row['request'], decision=row['kind'], calls=[]))
        else:
            require(turns and row['model_request'] == turns[-1]['request'], 'unmatched model request')
            calls = turns[-1]['calls']
            if event == 'proposed':
                require(row['action'] == len(calls)+1, 'missing proposal')
                calls.append(dict(action=row['action']))
            else:
                index = row['action']-1
                require(0 <= index < len(calls) and 'observation' not in calls[index]
                        and 0 <= row['status'] <= 2, 'unmatched action result')
                calls[index].update(observation=row['request'], status=('ok','error','denied')[row['status']],
                                    output_bytes=row['bytes'])
    require(all('observation' in c for t in turns for c in t['calls']), 'incomplete batch')
    return turns


def verify_feedback(body, calls):
    """Only count visible evidence from the actual next request, not the proposed reply."""
    reports = [m for m in body['messages'] if m['role'] == 'tool']
    require(calls and len(reports) >= len(calls), 'missing feedback')
    for report, call in zip(reports[-len(calls):], calls):
        value = json.loads(report['content'])
        require(report['tool_call_id'] == call['tool_id'] and value['status'] == call['status'],
                'mismatched feedback')
        call['visible_output_sha256'] = digest(value['output'].encode())


def run(peer, pages, escaped, code):
    def respond(body, turn):
        messages = [m for m in body['messages'] if m['role'] == 'tool']
        offset = 0
        if turn:
            result = json.loads(messages[-1]['content'])
            require(result['status'] == 'ok', 'tool error')
            final = json.loads(result['output'])
            require(final['path'] == 'sample' and final['bytes'] == PAGE, 'unexpected result')
            if not final['more']:
                return dict(text=final['content'].splitlines()[0]), None
            offset = final['offset']+final['bytes']
        count = min(8, pages-offset//PAGE)
        require(1 <= count <= 8, 'invalid progress')
        return dict(text=''.join(propose('read_file', dict(path='sample', offset=offset+i*PAGE, length=PAGE))
                                 for i in range(count))), None

    args = ['--allow-read', '--steps', '768', '--requests', '256', '--max-tokens', '16384',
            '--memory-keep-groups', '2', '--memory', 'checkpoint', '--memory-trigger-groups', '8',
            '--', TASK]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        pad = ('..."' if escaped else '....')*(PAGE//4)
        data = pad*(pages-1)+(code+'\n'+pad)[:PAGE]
        (root/'sample').write_text(data)
        command = [peer, 'run', '--provider', 'deepseek', '--model', 'local', '--reasoning-effort', 'high',
                   '--workspace', root, *args]
        # decision_peer replaces transport with stdin/stdout and requires model=local.
        result = interact(command, respond, True, chat_line)

    turns = parse_log(result['diagnostic'])
    report = dict(s.split('=', 1) for s in result['diagnostic'].split() if '=' in s)
    end = turns[-1]
    stop = dict(request=end['request'], dispatches=int(report['main_dispatches']),
                attempts=int(report['main_http_attempts']), host_api=int(report['host_api']),
                host_error=int(report['host_error']), finish=int(report['finish']),
                memory_error=report['memory_error'])
    require(not result['error'] and report['summary_dispatches'] == '0', 'unexpected transport')
    if result['exit'] == 1 and result['answer'].encode() == CAPACITY:
        require(end['decision'] == 3 and not end['calls'], 'missing local failure decision')
        turns.pop()
        stop.update(kind='request_capacity', error_sha256=digest(result['answer'].encode()))
    else:
        require(result['exit'] == 0 and result['answer'] == code and end['decision'] == 1, 'wrong final answer')
        stop.update(kind='complete', answer_sha256=digest(result['answer'].encode()))
    require(len(turns) == len(result['trace']), 'incomplete model trace')
    for i, (turn, item) in enumerate(zip(turns, result['trace'])):
        if i:
            verify_feedback(json.loads(item['request']), turns[i-1]['calls'])
            for prior in turns[i-1]['calls']:
                prior['shown_request'] = turn['request']
        reply = chat_line(item['text'], i+1)
        message = json.loads(reply)
        proposed = message['choices'][0]['message'].get('tool_calls', [])
        require(len(proposed) == len(turn['calls']), 'unmatched proposal')
        turn.update(event_id=message['id'], input_sha256=digest(item['request'].encode()),
                    response_sha256=digest(reply.encode()), bytes=item['bytes'])
        for call, wire in zip(turn['calls'], proposed):
            require(call['status'] == 'ok' and wire['function']['name'] == 'read_file', 'unexpected tool')
            call.update(tool_id=wire['id'], proposal_sha256=object_digest(wire['function']))
    return dict(kind='synthetic', task='read-final-page', scope_sha256=object_digest([args, pages, code]),
                pages=pages, quote_every=4 if escaped else 0, sample_sha256=digest(data.encode()),
                turns=turns, facts=[], stop=stop, delivery=None)


def check(peer, dest=None):
    cases = {'pressure': (23, True, 'AMBER'), 'plain': (23, False, 'AMBER'),
             'adjacent': (22, True, 'AMBER'), 'changed_answer': (23, False, 'IVORY')}
    traces = {key: run(peer, *spec) for key, spec in cases.items()}
    comparison = compare(traces['pressure'], traces['plain'])
    rows = {}
    for key, trace in traces.items():
        report = analyze(trace)
        turns = trace['turns']
        require(report['observations'] == trace['pages'], 'unexpected read count')
        rows[key] = dict(stop=report['stop'], dispatches=trace['stop']['dispatches'],
                         requests=[t['request'] for t in turns], request_bytes=[t['bytes'] for t in turns],
                         terminal_request=trace['stop']['request'], observations=report['observations'],
                         last_observation=report['last_observation'], quote_every=trace['quote_every'],
                         trace_sha256=digest((canonical(trace)+'\n').encode()))
    expected = dict(pressure='request_capacity', plain='complete', adjacent='complete', changed_answer='complete')
    left, right = traces['pressure']['turns'], traces['plain']['turns']
    matches = [t['response_sha256'] for t in left] == [t['response_sha256'] for t in right[:-1]]
    report = dict(kind='synthetic', peer_sha256=digest(peer.read_bytes()), cases=rows,
                  first_difference=comparison['first_difference'], same_proposals=matches,
                  reproduced=matches and {k: r['stop'] for k, r in rows.items()} == expected)
    if dest:
        dest.mkdir(mode=0o700)
        for key, trace in traces.items():
            (dest/(key+'.json')).write_text(canonical(trace)+'\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('peer', type=Path)
    parser.add_argument('--out', type=Path, help='new directory for sanitized synthetic traces')
    options = parser.parse_args()
    result = check(options.peer.resolve(strict=True), options.out)
    print(json.dumps(result, indent=2, sort_keys=True))
    raise SystemExit(int(not result['reproduced']))
