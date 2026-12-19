"""One hosted VM per task. Only this stdlib parent may send paid requests."""
import csv
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time

# From the paired, independently scored nop and oracle controls (48990832833).
TASKS = {
    'cancel-async-tasks': '1566331f6913b8a4f9af6779e90cabbb79edf1b15c126b6bc544912df3f14de5',
    'fix-git': '020f98d84ec6fd1565f699cc3195250882da952f4e6566c4561a615ad120c9de',
    'large-scale-text-editing': 'c02f82f532c630aeddd73cf9fd663ab77b07fb31517cbbca248450131e63ad71',
    'polyglot-c-py': 'abc8d22035f9bc34cddcabfdf8f6e75f7f1f3c4cc5788ba29214f9fdbcd68d7c',
    'regex-log': '8e6fca84d707d9c8736d83027308f7b9be7cbb2013df8fb40f4343c1c58bac1f',
    'constraints-scheduling': 'c76b747a7c7f518b984ed175328fe02cd3f8217e7610519bc3574a74bc7a695d',
    'financial-document-processor': '641c23e6004876314018a92b4c89217ea82614863c241e53e7c3957a29265852',
    'log-summary-date-ranges': 'f661ef345f023ef5a2dcdd056c353a1a2bbce29a70b04765c615c25e91b6b662',
    'multi-source-data-merger': '519d4eb971998ab2800b8a42457249550716cd158f7850d482a30fa60c2e7504',
    'sqlite-db-truncate': '149c8061043d593a987eea4a61d9d24a772957a7ddee70414574b70dafbe4b30',
}
# Independent nop / oracle pairs in Actions run 49451491892.
HOLDOUT = {
    'modernize-scientific-stack': '4701954b187290cfad50ddbd3d256b4804e42730c1dbe4ce8318b862451f4cde',
    'cobol-modernization': '1d068f63a7d36ec098b620a8b2062419c1a9a2eff6458bc3ff56eb325ebf5903',
    'overfull-hbox': '326608aa935d3fca72b7664656fa726c5d2361d4ae2a8806120f5bebb8fa2aa0',
    'prove-plus-comm': '7259264fd90083c754b0242a819d1d52ba064878071a8fc1d47289cd4fdb76a5',
    'schemelike-metacircular-eval': 'e7de1bcca18bd3a12c556963c57aabf7780094be76d5c06e8334eb4e25692365',
    'gcode-to-text': 'da01f2d512ea33f9f6b13d3f501e6b3d2e815c67774f7f036ca17135820caad9',
    'query-optimize': '43d687659eb88cb6acddbebb08bce32ac974c1cd3d979a9af9da8f0f223ac1dc',
    'raman-fitting': '4a2da9da84fd174c870258b7157bcb347e6acac5de43c02d2551745c45f0324a',
    'write-compressor': '7aa3946dadb964150bc0e579ab3108a57e30d107d2167d59c986279b205b02b6',
    'path-tracing': 'c0059cc8b4f539405befee4386b355bff397f9dabe2610bdff279fcb0453e808',
}
# Harbor 0.24 smoke tasks. Both profiles use the same worker and meter.
LONG = {'mu-long': '--long', 'mu-checkpoint': '--checkpoint'}
TERMINAL_21 = {
    'configure-git-webserver': 'e65f54853b52d76b5472dff961754b0ba78f1dd06b4a08ceb9c96614f52260ce',
    'portfolio-optimization': '9e47f44ac76ab6ae52cbcadc85923ff253ed4f044b7b4e457d75af1d041f703b',
    'rstan-to-pystan': '1abf8912a1a885c218b97f347559dcba74804c675e5afe653aba1e24be5de6a8',
}
# DeepSWE v1.1. Check both the task digest and the independent test counts.
DEEP_SWE = {
    'httpx-streaming-json-iteration': ('b86de924c64866943ab40a32089827bdbdfd45645c8f09ef5a382157b3463a51', 108, 1404),
    'tengo-destructuring-bindings': ('0c5c1991caca12c037432a85f568fb89c03b55c701b16d4ad3651bca5fa11035', 91, 132),
    'eicrud-keyset-pagination-cursor': ('c9dee74d5be2329d28522df54e959c834b1a221c08905f55c1a402831d489de1', 14, 168),
}
AGENTS = ('mu', 'pi', 'minimal')
PROGRESS_PAIR = ('mu-current', 'mu-guided')
REFERENCE_ARMS = {'progress': ('mu-original', 'pi'), 'parity': ('pi', 'codex')}
STUDIES = {'command': ('mu', 'mu-bash'), 'capture': ('mu-2k', 'mu-16k', 'mu-64k'),
           'progress': PROGRESS_PAIR + REFERENCE_ARMS['progress'],
           'path': ('mu-current', 'mu-path', 'mu-feedback'),
           'reading': ('mu-read-control', 'mu-read-path', 'mu-read-range', 'mu-files'),
           'parity': ('mu-read-control', 'mu-path', 'mu-files') + REFERENCE_ARMS['parity'],
           'compressor': ('mu-current', 'mu-check'),
           'reminder': ('mu-reminder-control', 'mu-reminder'),
           'output': ('mu-output-16384', 'mu-output-32768'),
           'search': ('mu-search-off', 'mu-search-on'),
           'position': ('mu-head-2048', 'mu-head-0', 'mu-head-1024'),
           'prompt': ('mu', 'mu-short'), 'budget': ('mu-20', 'mu-40'), 'memory': ('mu-keep', 'mu-adaptive')}
REMINDER = ' After this request, at most one more model request is available.'
WRITE_CLIENTS = frozenset(PROGRESS_PAIR + STUDIES['path'] + STUDIES['reading'] + STUDIES['compressor'] + STUDIES['reminder'])
MEASURED_STUDIES = ('output', 'position', 'search', 'progress', 'path', 'reading', 'parity', 'compressor', 'reminder')
MEASURED_CLIENTS = {client for study in MEASURED_STUDIES for client in STUDIES[study]} | LONG.keys()
TOOLS = {'read_file', 'edit_file', 'write_file', 'run_process', 'find_paths', 'search_text',
         'bash', 'read', 'edit', 'write'}
READ_ERRORS = ('read_open', 'read_directory', 'read_offset', 'read_nul', 'read_utf8', 'read_changed')
PRE_FORK_ERRORS = ('cwd_unavailable', 'process_setup')
TOOL_RESULTS = {
    'read_file': ('ok', 'error', *READ_ERRORS),
    'read_evidence': ('ok', 'error'),
    'write_file': ('ok', 'error', 'replaced', 'replaced_error', 'uncertain'),
    'edit_file': ('ok', 'error', 'replaced', 'replaced_error', 'uncertain'),
    'run_process': ('ok', 'error', 'exit_nonzero', *PRE_FORK_ERRORS),
    'find_paths': ('ok', 'error', 'partial'),
    'search_text': ('ok', 'error', 'partial'),
}
OUTCOMES = {'invalid', 'denied'}.union(*TOOL_RESULTS.values())
LIMIT = 1048576
CHAT_MAX_ACTIONS = 8  # Same per-reply limit as the worker's Chat adapter.
CHAT_ERRORS = frozenset(('input', 'request', 'request_capacity', 'transport', 'timeout', 'cancelled', 'wire_capacity',
                         'http_budget', 'http', 'protocol', 'length', 'unsupported_field', 'duplicate_id',
                         'action_limit', 'arguments', 'output_capacity', 'history'))
TOOL_COUNTS = ('invalid', 'truncated', 'nonzero', 'launch', 'timeouts')
DIAGNOSTICS = ('summary_dispatches', 'proposed', 'validated', 'authorized', 'executed', 'incomplete',
               'signals', 'not_started', 'tool_cleanup', 'cleanup_failed', 'observation_missing',
               'steps', 'last_request_id')


def resource_details(row):
    """Allow only measured session diagnostics. Older workers omit this field."""
    if 'resource' not in row:
        return None
    detail = row['resource']
    if (type(row.get('session_error')) is not int or row['session_error'] != 1
            or not isinstance(detail, dict) or set(detail) != {'stage', 'limit_bytes', 'required_bytes'}):
        raise ValueError('unexpected resource diagnostic')
    stage, limit, required = detail['stage'], detail['limit_bytes'], detail['required_bytes']
    if any(type(n) is not int or not 0 <= n < 2**64 for n in (limit, required)):
        raise ValueError('invalid byte count')
    if stage in ('summary', 'summary_input', 'restore_records'):
        if limit and (required > limit or (stage == 'restore_records' and not required)):
            return detail
    elif stage == 'json_workspace' and limit and not required:
        return detail
    elif stage in ('session_storage', 'restore_storage', 'auxiliary_storage', 'describe') and not (limit or required):
        return detail
    raise ValueError('unknown or contradictory resource diagnostic')


def mu_stop(result):
    if result['session_error'] == 3:
        return 'budget'
    if result['host_error'] or result['session_error']:
        return 'host'
    return {0: 'complete', 1: 'refusal', 2: 'cancelled', 3: 'model',
            4: 'budget', 5: 'capacity'}.get(result['finish'], 'kernel')


def request_limit(client):
    if client in LONG:
        return 256
    return 40 if client == 'mu-40' else 20


def step_limit(client):
    return 768 if client in LONG else 64


def output_limit(client):
    # Never trust a worker or an instruction to raise the upstream ceiling.
    return 32768 if client == 'mu-output-32768' else 16384


def billable_usage(event):
    return (event.get('model') == 'deepseek-flash'
            and all(type(event.get(k)) is int and event[k] >= 0 for k in ('input', 'output', 'hit', 'miss'))
            and event['input'] == event['hit'] + event['miss']
            and ('total' not in event or type(event['total']) is int and event['total'] == event['input'] + event['output']))


def metered(event, client):
    return (event.get('status') == 200 and billable_usage(event)
            and type(event.get('max_tokens')) is int and event['max_tokens'] == output_limit(client)
            and event['output'] <= event['max_tokens'])


def peak_cny(events):
    """Flash list price on 2026-12-18 at peak rates, not an invoice.

    Rates are fen per million tokens. Accumulate integers before converting
    to yuan. Only use events with valid, complete usage.
    """
    return sum(e['hit'] * 4 + e['miss'] * 200 + e['output'] * 800 for e in events) / 100_000_000


def worker_tools(client):
    names = ['read_file', 'write_file', 'edit_file', 'bash' if client == 'mu-bash' else 'run_process']
    if client == 'mu-search-on' or client in LONG:
        names.extend(['find_paths', 'search_text'])
    return names


def worker_command(client):
    """Select a fixed worker and optional switch before passing the task text."""
    if client in LONG:
        return 'mu-worker', [LONG[client]]
    if client in STUDIES['memory']:
        return 'mu-memory', [client]
    if client in STUDIES['search']:
        return 'mu-worker', ['--search'] if client == 'mu-search-on' else []
    if client in ('mu', 'mu-current', 'mu-read-control', 'mu-reminder-control') or client in STUDIES['output']:
        return 'mu-worker', []
    return client, []


def tasks_for(stage):
    if stage == 'compressor':
        return {'write-compressor': HOLDOUT['write-compressor']}
    if stage == 'reminder':
        return {'cobol-modernization': HOLDOUT['cobol-modernization']}
    return HOLDOUT if stage == 'parity' else TASKS


def schedule(task, stage):
    index = list(tasks_for(stage)).index(task)
    if stage not in ('pilot', 'cohort') and stage not in STUDIES:
        raise ValueError('unknown study')
    arms = STUDIES.get(stage, AGENTS)
    for sample in range(1, 4):
        if stage in STUDIES or (index == 0 and sample == 1) == (stage == 'pilot'):
            for offset in range(len(arms)):
                yield sample, arms[(index + sample - 1 + offset) % len(arms)]


# First batches are immutable, including interrupted passes.
FROZEN = {
    'parity': '88025352cc7b550e75fcb5c7aeb586468fc752f123c0ff0b3ac686382ee47c0f',
    'position': 'b53924937f17a9c182ae37bcd4c2ba9fa63d35064775e9ffb6f5374c23e5b3fa',
    'capture': '86df801aaf853623f553d1b3e8e98317339cacdb68d2284f67fe4766df15fc8d',
    'memory': 'b4ffb06b667bb281078a2c1d96b7139dcbbc44d7b24671d314ea7036a298b1a5',
}


def frozen_inventory(stage):
    data = Path(__file__).with_name(f'{stage}-inventory.csv').read_bytes()
    if hashlib.sha256(data).hexdigest() != FROZEN[stage]:
        raise ValueError('unexpected inventory; refusing to spend')
    rows = list(csv.DictReader(data.decode().splitlines()))
    spent = sum(int(r['http_attempts'] or 0) for r in rows)
    remaining = sum(request_limit(r['client']) for r in rows if r['state'] != 'finished')
    if spent + remaining > sum(request_limit(r['client']) for r in rows):
        raise ValueError('recovery exceeds the original HTTP ceiling')
    return rows


def pending(task, stage):
    if stage not in FROZEN:
        for sample, client in schedule(task, stage):
            yield sample, client, None
        return
    rows = frozen_inventory(stage)
    # The frozen digest binds the three separately approved HTTP 402
    # interruptions. Unused request capacity cannot authorize other retries.
    if stage == 'parity':
        for row in rows:
            if row['state'] == 'finished':
                continue
            if row['state'] == 'not_started' and not row['http_attempts']:
                continue
            if row['state'] == 'interrupted' and row.get('stop') == 'http_402':
                continue
            raise ValueError('only untouched slots or approved HTTP 402 interruptions may be scheduled')
    slots = [r for r in rows if r['task'] == task]
    if [(int(r['sample']), r['client']) for r in slots] != list(schedule(task, stage)):
        raise ValueError('schedule differs from the first attempt')
    for slot in slots:
        if slot['state'] in ('interrupted', 'not_started'):
            yield int(slot['sample']), slot['client'], slot['state']


def plan(stage):
    # A checked-in final table closes the study, not just the current run ID.
    if stage not in STUDIES and stage not in ('pilot', 'cohort'):
        raise ValueError('unknown study')
    name = stage if stage in STUDIES else 'trials'
    if Path(__file__).with_name(name + '.csv').is_file():
        raise ValueError('study already reported; refusing to spend')
    return [task for task in tasks_for(stage) if list(pending(task, stage))]


def batch(task, stage, phase):
    # The first sample of task one belongs exclusively to the pilot. The
    # matrix cannot spend these slots again, even after a failed pilot.
    if stage != 'parity':
        if phase is not None:
            raise ValueError('unexpected phase')
        yield from pending(task, stage)
        return
    first = task == next(iter(HOLDOUT))
    if phase not in ('pilot', 'rest') or (phase == 'pilot' and not first):
        raise ValueError('invalid parity batch')
    for slot in pending(task, stage):
        if (first and slot[0] == 1) == (phase == 'pilot'):
            yield slot


def host_capacity(row):
    return (row['stop'] == 'host' and row.get('session_error') == 0
            and row.get('host_error') == 2 and row.get('finish') == -1)


def terminal_reply_matches(finish, event):
    """Check only facts recorded by the bridge, never infer a refusal from text."""
    calls, reason = event.get('tools'), event.get('finish')
    if not isinstance(calls, list):
        return False
    if finish == 0:
        return reason == 'stop' and not calls
    if finish == 1:
        # The private refusal field can override a normal finish reason.
        return len(calls) <= CHAT_MAX_ACTIONS and reason in ('stop', 'tool_calls', 'content_filter', 'sensitive')
    return finish == 3  # A model failure can precede validation of any field.


def summary_rejected(row):
    """A final, metered auxiliary reply may fail after the task has been solved."""
    last = row['events'][-1]
    if not (row.get('study') == 'memory' and row.get('client') == 'mu-adaptive'
            and row.get('host_error') == 7 and row.get('finish') == -1
            and row.get('summary_error') == 0 and row.get('summary_dispatches', 0) > 0
            and last.get('summary') is True and last.get('status') == 200):
        return False
    if row.get('summary_finish') == 5:
        # The auxiliary kernel has no action slots. A valid Chat batch
        # reaches this capacity stop before any tool can execute.
        calls = last.get('tools')
        return (last.get('finish') == 'tool_calls' and isinstance(calls, list)
                and 1 <= len(calls) <= CHAT_MAX_ACTIONS)
    return terminal_reply_matches(row.get('summary_finish'), last)


def reference_length(row):
    """Recognize a provider output limit without rewriting an external CLI's exit or grade."""
    if row.get('study') != 'parity' or not row.get('events'):
        return False
    last = row['events'][-1]
    if last.get('finish') != 'length':
        return False
    if row['client'] == 'codex':
        return row['stop'] == 'model'
    # Pi 1.10.0 can request another turn after a partial tool call. Only
    # the observed, tool-free, fully metered terminal case explains an exit.
    return (row['client'] == 'pi' and row['stop'] == 'client_exit'
            and last.get('tools') == [] and last.get('output') == output_limit('pi')
            and row.get('dispatches') == len(row['events'])
            and row.get('observations') == last.get('observations'))


def finished(row):
    # A measured reservation stop has a complete scoreable trace. Never
    # mistake a cleanup, observation or bridge failure for a trial result.
    if (row['error'] or not row['events'] or row.get('cleanup_failed') or row.get('tool_cleanup')
            or row.get('observation_missing')):
        return False
    if row.get('study') in MEASURED_STUDIES and not all(metered(e, row['client']) for e in row['events']):
        return False
    if row.get('study') in MEASURED_STUDIES or 'steps' in row:
        if row['stop'] == 'host' and row.get('session_error') == 4:
            return summary_rejected(row)
        return (host_capacity(row) or row['stop'] in ('complete', 'refusal', 'model', 'budget')
                or reference_length(row))
    return row['stop'] in ('complete', 'refusal', 'cancelled', 'model', 'budget', 'capacity', 'host')


def instruction_suffix(client, terminal=False):
    if client in LONG:
        if terminal:
            return ('\n\nWork autonomously in this disposable container. Complete the requested task and '
                    'verify the result locally before finishing. Use the network only to install required '
                    'dependencies. Do not access the grader, reference answers, credentials, agent runtime or logs.')
        return ('\n\nWork autonomously in this disposable offline repository. Inspect the code, implement '
                'the request, run relevant tests, and complete the requested Git delivery. Check the '
                'result before finishing. Do not access tests outside the repository, the grader, '
                'reference answers, credentials, agent runtime or logs.')
    # Keep the historical prompt identical elsewhere. A fixed numeric hint
    # would misstate the budget in one arm or introduce a second variable.
    hint = '' if client in STUDIES['budget'] else ' You have up to 20 model turns.'
    return ('\n\nWork autonomously in this disposable offline container.' + hint +
            ' Implement the requested changes and verify them locally before finishing. Stay within the task. '
            'Do not access the grader, reference answers, credentials, agent runtime or logs.')


def post(key, payload, client):
    # No redirects, proxy discovery, endpoint selection or automatic retries.
    connection = http.client.HTTPSConnection('api.deepseek.com', timeout=360)
    try:
        connection.request('POST', '/responses' if client == 'codex' else '/chat/completions', payload,
                           {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
        response = connection.getresponse()
        return response.status, response.read(LIMIT + 1) if response.status == 200 else b''
    finally:
        connection.close()


def label(value):
    return value if isinstance(value, str) and re.fullmatch(r'[a-zA-Z0-9_.:/-]{1,96}', value) else None


WRITE_SHAPES = ('unparsed', 'fields', 'missing_overwrite', 'overwrite_type', 'absolute_path', 'other')
READ_SHAPES = ('unparsed', 'argument_size', 'fields', 'path_type', 'path_size', 'absolute_path', 'path_component',
               'offset_type', 'offset_range', 'length_type', 'length_range', 'other')


def proposal_arguments(raw):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError('duplicate key')
        return obj

    if not isinstance(raw, str):
        raise ValueError('missing argument string')
    return json.loads(raw, object_pairs_hook=unique)


def read_shape(raw):
    """Label the first observable mismatch. Never infer execution from a proposal."""
    try:
        if isinstance(raw, str) and len(raw.encode()) > 8192:
            return 'argument_size'
        args = proposal_arguments(raw)
        if not isinstance(args, dict) or args.keys() != {'path', 'offset', 'length'}:
            return 'fields'
        path = args['path']
        if not isinstance(path, str):
            return 'path_type'
        if '\0' in path:
            return 'unparsed'
        if len(path.encode()) >= 1024:
            return 'path_size'
    except (ValueError, RecursionError):
        return 'unparsed'
    if path.startswith('/'):
        return 'absolute_path'
    if any(part in ('', '.', '..') for part in path.split('/')):
        return 'path_component'
    for field, minimum, maximum in (('offset', 0, 2**63 - 1), ('length', 1, 4096)):
        if type(args[field]) is not int:
            return field + '_type'
        if not minimum <= args[field] <= maximum:
            return field + '_range'
    return 'other'


def write_shape(raw):
    """Describe one observable property. Only the Host knows whether a call was accepted."""
    try:
        args = proposal_arguments(raw)
    except (ValueError, RecursionError):
        return 'unparsed'
    if not isinstance(args, dict) or not all(isinstance(args.get(k), str) for k in ('path', 'content')):
        return 'fields'
    if 'overwrite' not in args:
        return 'missing_overwrite'
    if type(args['overwrite']) is not bool:
        return 'overwrite_type'
    if len(args) != 3:
        return 'fields'
    return 'absolute_path' if args['path'].startswith('/') else 'other'


def argument_issue(raw):
    """Describe malformed proposals without saving arguments or overriding the adapter."""
    if not isinstance(raw, str):
        return 'not_string'
    try:
        obj = proposal_arguments(raw)
    except json.JSONDecodeError as error:
        for text, tag in (('Invalid \\escape', 'escape'), ('Invalid control', 'control'),
                          ('Unterminated string', 'unterminated'), ('Extra data', 'extra'),
                          ('delimiter', 'delimiter')):
            if text in error.msg:
                return tag
        return 'syntax'
    except (ValueError, RecursionError):
        return 'unparsed'
    return None if isinstance(obj, dict) else 'not_object'


def proposal(call, allowed=TOOLS):
    """Measure an untrusted proposal without modifying the packet Chat will judge."""
    function = call.get('function') if isinstance(call, dict) else None
    name = function.get('name') if isinstance(function, dict) else None
    if not isinstance(name, str) or name not in allowed:
        name = 'other'  # A length stop may include an incomplete call.
    if name == 'run_process' and len(function) == 2 and isinstance(function.get('arguments'), str):
        # A command is its cwd and ordered argv. JSON whitespace and key
        # order must not hide a rerun. Never repair an incomplete proposal.
        try:
            args = json.loads(function['arguments'], object_pairs_hook=lambda pairs: dict(pairs) if len(pairs) == 2 else None)
        except (ValueError, RecursionError):
            args = None
        if (isinstance(args, dict) and args.keys() == {'cwd', 'argv'} and isinstance(args['cwd'], str)
                and isinstance(args['argv'], list) and all(isinstance(a, str) for a in args['argv'])):
            command = json.dumps([args['cwd'], args['argv']]).encode()
            return name, hashlib.sha256(b'command:' + command).digest()
    return name, hashlib.sha256(json.dumps(function, sort_keys=True).encode()).digest()


CODEX_TOOLS = {('function', 'exec_command'), ('function', 'write_stdin'), ('custom', 'apply_patch')}
CODEX_NAMES = {name for _, name in CODEX_TOOLS}


def responses_request(packet):
    """Keep native Responses history. Only local CLI tools are in the comparison."""
    items, tools = packet.get('input'), packet.get('tools')
    if (not isinstance(items, list) or not items or not isinstance(tools, list)
            or packet.get('model') != 'deepseek-flash' or packet.get('reasoning', {}).get('effort') != 'max'
            or packet.get('tool_choice') != 'auto' or packet.get('stream') is not True):
        return None
    # The non-interactive CLI can advertise a user messaging namespace.
    # No operator or remote tools are available to any arm.
    tools = [t for t in tools if (t.get('type'), t.get('name')) != ('namespace', 'message_user')]
    if len(tools) != len(CODEX_TOOLS) or {(t.get('type'), t.get('name')) for t in tools} != CODEX_TOOLS:
        return None
    for item in items:
        if item.get('type') not in ('message', 'reasoning', 'function_call', 'function_call_output',
                                    'custom_tool_call', 'custom_tool_call_output'):
            return None
        parts = item.get('content') or item.get('output')
        if isinstance(parts, list) and any(p.get('type') not in ('input_text', 'output_text', 'reasoning_text')
                                           for p in parts):
            return None
    request = dict(model='deepseek-flash', input=items, tools=tools, tool_choice='auto', stream=False,
                   reasoning={'effort': 'max'}, max_output_tokens=output_limit('codex'))
    if 'instructions' in packet:
        request['instructions'] = packet['instructions']
    return request


def responses_calls(reply):
    """Project only the observations needed by the shared meter, leaving the response intact."""
    calls = []
    message = False
    for item in reply['output']:
        kind = item['type']
        if kind in ('function_call', 'custom_tool_call'):
            field = 'arguments' if kind == 'function_call' else 'input'
            calls.append(dict(function=dict(name=item.get('name'), arguments=item.get(field))))
        elif kind == 'message' and item.get('role') == 'assistant':
            message = True
        elif kind != 'reasoning':
            raise ValueError('unexpected output item')
    if reply['status'] == 'incomplete':
        return 'length', calls
    if reply['status'] != 'completed' or not (message or calls):
        raise ValueError('missing final message or tool call')
    return 'tool_calls' if calls else 'stop', calls


class Meter:
    def __init__(self, send, client=None, *, initial=None, ledger=None, request_cap=None, peak_cap=10):
        # A smaller study may tighten the transport budget without changing
        # the worker profile. Never let a caller expand the frozen limits.
        self.request_cap = request_limit(client) if request_cap is None else request_cap
        self.peak_cap = peak_cap
        if (type(self.request_cap) is not int or not 0 < self.request_cap <= request_limit(client)
                or type(peak_cap) is not int or not 0 < peak_cap <= 10
                or (client not in LONG and peak_cap != 10)):
            raise ValueError('invalid transport budget')
        self.send = send
        self.client = client
        self.initial = initial
        self.ledger = ledger
        self.events = []
        self.stop = None
        self.seen = {}

    def chat_request(self, packet):
        messages, tools = packet.get('messages'), packet.get('tools')
        if not isinstance(messages, list) or not messages:
            return None
        if self.client in LONG:
            # The worker uses the leaderboard ID. Only this fixed provider
            # transport maps it to the native service alias.
            if (packet.get('model') != 'deepseek-ai/DeepSeek-V4.1-Flash'
                    or packet.get('reasoning_effort') != 'high' or packet.get('stream') is not False
                    or packet.get('max_tokens') != output_limit(self.client) or packet.get('tool_choice') != 'auto'
                    or not isinstance(tools, list) or any(t.get('type') != 'function' for t in tools)):
                return None
            names = worker_tools(self.client)
            if [t['function']['name'] for t in tools] not in (names, names + ['read_evidence']):
                return None
            return dict(model='deepseek-flash', reasoning_effort='high', stream=False,
                        max_tokens=output_limit(self.client), messages=messages, tools=tools, tool_choice='auto')
        # The separate one-decision Host has no tool registry. A malformed main
        # request must never silently become a tool-free model call.
        summary = (self.client == 'mu-adaptive' and 'tools' not in packet and 'tool_choice' not in packet
                   and len(self.events) >= 5 and not self.events[-1]['summary']
                   and [m.get('role') for m in messages] == ['system', 'user']
                   and messages[0].get('content', '').startswith(
                       'Summarize historical evidence for a continuing task. You have no tools.'))
        if not summary and not (isinstance(tools, list) and tools
                and all(t.get('type') == 'function' and t['function']['name'] in TOOLS for t in tools)):
            return None
        if (not summary and self.client and self.client.startswith('mu')
                and [t['function']['name'] for t in tools] != worker_tools(self.client)):
            return None
        request = dict(model='deepseek-flash', reasoning_effort='max', stream=False, max_tokens=output_limit(self.client),
                       messages=messages)
        if not summary:
            request.update(tools=tools, tool_choice='auto')
        return request

    def request(self, packet):
        if self.stop:
            return None
        if len(self.events) >= self.request_cap:
            self.stop = 'budget'
            return None
        # Check before sending. A response may itself cross the threshold.
        if self.client in LONG and peak_cny(self.events) >= self.peak_cap:
            self.stop = 'cost_budget'
            return None
        codex = self.client == 'codex'
        request = responses_request(packet) if codex else self.chat_request(packet)
        if request is None:
            self.stop = 'bad_request'
            return None
        payload = json.dumps(request, ensure_ascii=False).encode()
        if len(payload) > LIMIT:
            self.stop = 'capacity'
            return None
        event = dict(utc=int(time.time()), request_bytes=len(payload), max_tokens=output_limit(self.client))
        if codex:
            items = request['input']
            event.update(observations=sum(m['type'] in ('function_call_output', 'custom_tool_call_output') for m in items),
                         reasoning_replays=sum(m['type'] == 'reasoning' and bool(m.get('content')) for m in items))
        else:
            messages = request['messages']
            event.update(observations=sum(m['role'] == 'tool' for m in messages),
                         reasoning_replays=sum(bool(m.get('reasoning_content')) for m in messages))
            if self.client in STUDIES['reminder']:
                # Reject a missing, repeated or misplaced reminder before sending.
                text = messages[0].get('content')
                expected = self.client == 'mu-reminder' and len(self.events) + 1 == 19
                if (messages[0]['role'] != 'system' or not isinstance(text, str)
                        or text.count(REMINDER) != int(expected) or (expected and not text.endswith(REMINDER))):
                    self.stop = 'bad_request'
                    return None
                event['reminder'] = text.endswith(REMINDER)
        if self.client in LONG:
            if not self.events:
                event['initial_sha256'] = hashlib.sha256(payload).hexdigest()
                if self.initial is not None and self.initial != event['initial_sha256']:
                    self.stop = 'initial_mismatch'
                    return None
            event['projected'] = bool(self.events) and messages[-1]['role'] == 'user'
        if self.client in STUDIES['memory']:
            event['summary'] = 'tools' not in request
        # Write ahead of the possible send. A missing receipt is an
        # unresolved attempt even when the independent grader never exits.
        if self.ledger is not None:
            print(json.dumps(dict(attempt=len(self.events) + 1)), file=self.ledger, flush=True)
        self.events.append(event)
        try:
            return self.exchange(payload, event)
        finally:
            if self.ledger is not None:
                print(json.dumps(dict(receipt=len(self.events), **event)), file=self.ledger, flush=True)

    def exchange(self, payload, event):
        codex = self.client == 'codex'
        start = time.monotonic()
        try:
            status, body = self.send(payload)
        except TimeoutError:
            self.stop = 'timeout'
            return None
        except (OSError, http.client.HTTPException):
            self.stop = 'transport'
            return None
        finally:
            event['elapsed_ms'] = round((time.monotonic() - start) * 1000)
        event['status'] = status
        if status != 200:
            self.stop = f'http_{status}'
            return None
        if len(body) > LIMIT:
            self.stop = 'response_capacity'
            return None
        # JSONL framing requires re-encoding. Never collapse duplicate names
        # into an executable proposal. Keep only unambiguous usage on failure.
        ambiguous = False

        def unique(pairs):
            nonlocal ambiguous
            obj = {}
            for key, value in pairs:
                if key in obj:
                    ambiguous = True
                    value = None
                obj[key] = value
            return obj

        try:
            reply = json.loads(body.decode('utf-8'), object_pairs_hook=unique)
            usage = reply.get('usage')
            if not isinstance(usage, dict):
                usage = {}
            if codex:
                cached = (usage.get('input_tokens_details') or {}).get('cached_tokens')
                counters = dict(input=usage.get('input_tokens'), output=usage.get('output_tokens'), hit=cached)
                if type(cached) is int and type(counters['input']) is int:
                    counters['miss'] = counters['input'] - cached
            else:
                counters = dict(input=usage.get('prompt_tokens'), output=usage.get('completion_tokens'),
                                hit=usage.get('prompt_cache_hit_tokens'), miss=usage.get('prompt_cache_miss_tokens'))
            for name, value in counters.items():
                if type(value) is int and value >= 0:
                    event[name] = value
            if 'total_tokens' in usage:
                total = usage['total_tokens']
                event['total'] = total if type(total) is int and total >= 0 else None
            event['model'] = label(reply.get('model'))
            if ambiguous:
                raise ValueError('ambiguous response')
            # Stop before a new decision can spend again, even in this trial.
            if self.client in MEASURED_CLIENTS and not metered(event, self.client):
                self.stop = 'invalid_metering'
                return None
            if codex:
                finish, calls = responses_calls(reply)
            else:
                choice = reply['choices'][0]
                finish, calls = label(choice.get('finish_reason')), choice['message'].get('tool_calls')
            event.update(finish=finish, tools=[], repeated=0, call_groups=[])
            for call in (calls if isinstance(calls, list) else []):
                allowed = TOOLS | {'read_evidence'} if self.client in LONG else TOOLS
                name, digest = proposal(call, CODEX_NAMES if codex else allowed)
                event['tools'].append(name)
                # Label only the first observable issue. The Chat adapter
                # remains responsible for accepting or rejecting the batch.
                if ('argument_issue' not in event and
                        ((self.client in LONG and name != 'other') or
                         (self.client in STUDIES['parity'] and name in TOOL_RESULTS))):
                    issue = argument_issue(call['function'].get('arguments'))
                    if issue:
                        event.update(argument_issue=issue, argument_index=len(event['tools']) - 1)
                if name == 'write_file' and self.client in WRITE_CLIENTS:
                    event.setdefault('write_shapes', []).append(write_shape(call['function'].get('arguments')))
                if name == 'read_file' and (self.client in STUDIES['reading'] or self.client == 'mu-path'):
                    event.setdefault('read_shapes', []).append(read_shape(call['function'].get('arguments')))
                event['repeated'] += digest in self.seen
                # Only a trial-local ordinal leaves the meter. The digest
                # and arguments never appear in the artifact.
                event['call_groups'].append(self.seen.setdefault(digest, len(self.seen) + 1))
            # No reasoning, arguments, output text or provider headers in logs or artifacts.
            return json.dumps(reply, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
            self.stop = 'invalid_response'
            return None


def serve(server, child, meter):
    server.settimeout(1)
    while child.poll() is None:
        try:
            channel, _ = server.accept()
            break
        except TimeoutError:
            continue
    else:
        return
    with channel, channel.makefile('rb') as stream:
        while line := stream.readline(LIMIT + 1):
            if len(line) > LIMIT or not line.endswith(b'\n'):
                meter.stop = 'capacity'
                break
            try:
                response = meter.request(json.loads(line))
            except (ValueError, KeyError, TypeError, AttributeError):
                meter.stop = 'bad_request'
                break
            if not response:
                break
            try:
                channel.sendall(response + b'\n')
            except OSError:
                meter.stop = 'client_closed'
                break


def run_trial(task, sample, client, send, *, initial=None, ledger=None):
    long_task = client in LONG
    terminal = long_task and task in TERMINAL_21
    if terminal:
        checksum_expected = TERMINAL_21[task]
    elif long_task:
        checksum_expected, f2p, p2p = DEEP_SWE[task]
    else:
        checksum_expected = (HOLDOUT if task in HOLDOUT else TASKS)[task]
    job = f'{client}-{sample}'
    meter = Meter(send, client, initial=initial, ledger=ledger)
    print('Starting', task, job, flush=True)
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as private, socket.socket(socket.AF_UNIX) as server:
        addr = private + '/model.sock'
        server.bind(addr)
        server.listen(1)
        env = dict(HOME=private, PATH=os.environ['PATH'], LITELLM_LOCAL_MODEL_COST_MAP='True',
                   PYTHONPATH=os.pathsep.join(str(Path('benchmarks', p).resolve()) for p in ('harbor', 'live')),
                   BENCH_SOCKET=addr, BENCH_CLIENT=client, BENCH_CHECKSUM=checksum_expected)
        folder = 'upstream/tasks' if long_task else 'tasks'
        environment = 'live_agent:TerminalDocker' if terminal else 'docker'
        command = ['harbor', 'run', '--path', f'{folder}/{task}', '--agent', 'live_agent:Live',
                   '-e', environment, '-n', '1', '-k', '1', '--max-retries', '0', '--no-force-build',
                   '--job-name', job, '--delete', '--quiet']
        # The subprocess inherits neither the API secret nor GitHub's runner environment.
        with subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as child:
            serve(server, child, meter)
            exit_code = child.wait()
    paths = list(Path('jobs', job).glob('*/result.json'))
    trial = json.loads(paths[0].read_text()) if len(paths) == 1 else {}
    error = label((trial.get('exception_info') or {}).get('exception_type'))
    metadata = (trial.get('agent_result') or {}).get('metadata') or {}
    rewards = (trial.get('verifier_result') or {}).get('rewards') or {}
    reward = rewards.get('reward')
    checksum = label(trial.get('task_checksum'))
    if not trial or checksum != checksum_expected or (trial.get('agent_info') or {}).get('name') != client:
        error = error or 'MissingOrMismatchedTrial'
    if reward not in (0, 1) or (exit_code and not error):
        error = error or 'VerifierOrHarborFailure'
    row = dict(task=task, sample=sample, client=client, checksum=checksum, error=error,
               reward=reward if reward in (0, 1) else None, stop=meter.stop or label(metadata.get('stop')),
               seconds=round(time.monotonic() - start, 2), events=meter.events)
    if long_task:
        if meter.events and all(metered(e, client) for e in meter.events):
            row['peak_cny'] = peak_cny(meter.events)
        if error and sample == 0:
            # A synthetic preflight may report the failed invariant. Never
            # export arbitrary exception text, even in a credential-free run.
            row['stage'] = {
                'unexpected Docker network namespace': 'network_namespace',
                'unexpected trial mount': 'mount',
                'expected offline agent phase': 'network_policy',
                'unexpected terminal network policy': 'network_policy',
                'package allowlist missing': 'dependency_policy',
                'dependency check failed': 'dependency_check',
                'task differs from the controls': 'task_identity',
                'unacceptable trial isolation': 'container_isolation',
            }.get((trial.get('exception_info') or {}).get('exception_message'), 'harbor')
    if terminal:
        if trial.get('task_name') != 'terminal-bench/' + task or trial.get('verifier_environment_mode') != 'shared':
            row['error'] = row['error'] or 'UnexpectedVerifier'
    elif long_task:
        delivery = metadata.get('delivery')
        row['delivery'] = delivery if delivery in ('clean', 'pending', 'committed', 'both') else 'unknown'
        if trial.get('task_name') != 'datacurve/' + task or trial.get('verifier_environment_mode') != 'separate':
            row['error'] = row['error'] or 'UnexpectedVerifier'
        for kind, total in (('f2p', f2p), ('p2p', p2p)):
            passed = rewards.get(kind + '_passed')
            if rewards.get(kind + '_total') != total or type(passed) is not int or not 0 <= passed <= total:
                row['error'] = row['error'] or 'InvalidTestCounts'
            else:
                row[kind + '_passed'] = passed
                row[kind + '_total'] = total
    for name in ('dispatch_limit', 'dispatches', 'observations', 'host_error', 'session_error', 'finish', 'agent_ms', 'tool_errors',
                 'denied', 'generations', 'archived_records', 'summary_finish', 'summary_error', *TOOL_COUNTS, *DIAGNOSTICS):
        if type(metadata.get(name)) is int:
            row[name] = metadata[name]
    try:
        if detail := resource_details(metadata):
            row['resource'] = detail
    except ValueError:
        row['error'] = row['error'] or 'InvalidWorkerResource'
    # On a provider stop the bridge closes before a worker can publish
    # terminal diagnostics. Preserve that interruption for the inventory.
    if client.startswith('mu') and client != 'mu-original' and (not meter.stop or 'outcomes' in metadata):
        outcomes = metadata.get('outcomes')
        if (not isinstance(outcomes, list) or len(outcomes) > step_limit(client)
                or len(outcomes) != row.get('observations')
                or any(not isinstance(t, str) or t not in OUTCOMES for t in outcomes)):
            row['error'] = row['error'] or 'InvalidWorkerOutcomes'
        else:
            row['outcomes'] = outcomes
    if metadata.get('chat_error') == 'none' or metadata.get('chat_error') in CHAT_ERRORS:
        row['chat_error'] = metadata['chat_error']
    return row


def main():
    stage, task = sys.argv[1:3]
    phase, = sys.argv[3:] or [None]
    if os.getenv('GITHUB_ACTIONS') != 'true' or os.getenv('GITHUB_RUN_ATTEMPT') != '1':
        raise SystemExit('Only the first attempt of the authorized hosted run is supported.')
    if task not in plan(stage):
        raise SystemExit('Task not scheduled for this run.')
    key = os.environ.pop('BENCH_MODEL_API_KEY', '').strip()
    if not key or not key.isascii() or not key.isprintable():
        raise SystemExit('Missing or invalid secret format.')
    with open('trials.jsonl', 'x') as output:
        for sample, client, prior in batch(task, stage, phase):
            row = run_trial(task, sample, client, lambda payload: post(key, payload, client))
            if prior:
                row['resumed_from'] = prior
            if stage in STUDIES:
                row['study'] = stage
            print(json.dumps(row), file=output, flush=True)
            print(task, sample, client, 'reward', row['reward'], 'stop', row['stop'], 'error', row['error'],
                  'requests', len(row['events']), 'seconds', row['seconds'], flush=True)
            if not finished(row):
                raise SystemExit('Paused on infrastructure, provider or integration error; no automatic retry.')


if __name__ == '__main__':
    main()
