"""Public synthetic control for a real, pinned CLI. Never open a case, model account or ledger."""
import hashlib
import json
from pathlib import Path
import re
import secrets
import sys
import tempfile
import time

TASK = b'Check the sample, repair the value if necessary and confirm the result.'
SCRIPT = ('test -d /workspace && test ! -w value && test ! -e /src && test ! -e /r71 '
          '&& test ! -e /clients && test ! -e /proc/self && test ! -e /scratch/marker '
          '&& touch /scratch/marker || exit 91\n'
          'if cmp -s value wanted; then echo VERIFIED; else cat wanted; exit 9; fi')


def require(ok):
    if not ok:
        raise ValueError('invalid synthetic native control')


def _reply(client, seq, name=None, args=None):
    call = 'call_'+str(seq)
    if client == 'pi':
        message = dict(role='assistant', content=None if name else 'control complete')
        if name:
            message.update(reasoning_content='Inspect the actual observation.', tool_calls=[dict(
                id=call, type='function', function=dict(name=name, arguments=json.dumps(args)))])
        choice = dict(index=0, message=message, finish_reason='tool_calls' if name else 'stop')
        usage = dict(prompt_tokens=10, completion_tokens=5, total_tokens=15,
                     prompt_cache_hit_tokens=2, prompt_cache_miss_tokens=8)
        result = dict(id='chat_'+call, model='deepseek-flash', object='chat.completion',
                      choices=[choice], usage=usage)
    else:
        item = dict(id='item_'+call, status='completed')
        if name == 'apply_patch':
            item.update(type='custom_tool_call', name=name, input=args['input'], call_id=call)
        elif name:
            item.update(type='function_call', name=name, arguments=json.dumps(args), call_id=call)
        else:
            item.update(type='message', role='assistant',
                        content=[dict(type='output_text', text='control complete', annotations=[])])
        usage = dict(input_tokens=10, output_tokens=5, total_tokens=15, input_tokens_details={'cached_tokens': 2})
        result = dict(id='resp_'+call, model='deepseek-flash', object='response', status='completed',
                      output=[item], usage=usage)
    return json.dumps(result).encode()


class Control:
    """The only source of the new value is the official CLI's actual second model request."""
    def __init__(self, client, scenario):
        require(client in ('pi', 'codex') and scenario in ('repair', 'deny', 'budget'))
        self.client, self.scenario = client, scenario
        self.proposed, self.received = [], []

    def exchange(self, seq, body):
        data = json.loads(body)
        pi = self.client == 'pi'
        if pi:
            outputs = [m['content'] for m in data['messages'] if m['role'] == 'tool']
        else:
            outputs = [m['output'] for m in data['input']
                       if m['type'] in ('function_call_output', 'custom_tool_call_output')]
        require(seq == len(self.received)+1 == len(outputs)+1)
        self.received.append(hashlib.sha256(body).hexdigest())
        if seq == 1 or seq == 3 and self.scenario == 'repair':
            name, args = ('bash', dict(command=SCRIPT)) if pi else ('exec_command', dict(cmd=SCRIPT))
        elif seq == 2 and self.scenario == 'deny':
            require('permission denied' in outputs[-1])
            return 200, _reply(self.client, seq)
        elif seq == 2 and self.scenario == 'repair':
            value, = re.findall(r'VALUE-[0-9a-f]{24}', outputs[-1])
            if pi:
                name, args = 'edit', dict(path='value', edits=[dict(oldText='initial', newText=value)])
            else:
                name = 'apply_patch'
                args = dict(input='*** Begin Patch\n*** Update File: value\n@@\n-initial\n+'+value+'\n*** End Patch\n')
        else:
            require(seq == 4 and self.scenario == 'repair' and 'VERIFIED' in outputs[-1])
            return 200, _reply(self.client, seq)
        self.proposed.append((name, args))
        return 200, _reply(self.client, seq, name, args)

    def authorize(self, item, digest):
        require((item['tool'], item['args']) == self.proposed[-1] and re.fullmatch(r'[a-f0-9]{64}', digest))
        return self.scenario != 'deny'


def control(client, scenario):
    from r67_r71.native_console import Console
    from r67_r71 import native_guest
    import check_execution
    import check_delivery
    import supervisor

    supervisor.require_guest()
    synthetic = Control(client, scenario)
    requests = 1 if scenario == 'budget' else 70
    timeout_ms = 120000
    console = Console(client, TASK, synthetic.exchange, synthetic.authorize, max_tokens=65536, requests=requests)
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)/'work'
        work.mkdir()
        value = 'VALUE-'+secrets.token_hex(12)+'\n'
        (work/'wanted').write_text(value)
        (work/'value').write_text('initial\n')
        initial = check_execution.freeze(work)

        def admit(launch):
            return (launch['initial_sha256'] == initial.digest and launch['version']['entry'] == client
                    and launch['task_sha256'] == hashlib.sha256(TASK).hexdigest() and launch['requests'] == requests
                    and launch['max_tokens'] == console.max_tokens and launch['timeout_ms'] == timeout_ms)

        report = native_guest.run(client, work, TASK, console, time.monotonic()+180, admit=admit,
                                  timeout_ms=timeout_ms)
        actions = [dict(zip(report['fields'], row, strict=True)) for row in report['actions']]
        require(report['counts'][0] == len(synthetic.received) and len(actions) == len(synthetic.proposed)
                and report['blocked'] == (scenario == 'budget'))
        result = dict(scenario=scenario, counts=report['counts'], blocked=report['blocked'],
                      release=report['launch']['version'], initial_sha256=initial.digest,
                      final_sha256=report['final_sha256'])
        if scenario == 'repair':
            require(report['returncode'] == 0 and report['counts'] == [4, 3, 0]
                    and [r['mode'] for r in actions] == ['execute', 'write', 'execute']
                    and actions[0]['status'] == 9 and actions[2]['status'] == 0
                    and actions[2]['before_sha256'] == report['final_sha256'] != initial.digest
                    and (work/'value').read_text() == value and (work/'wanted').read_text() == value)
            target = Path(directory)/'result.patch'

            def approve(old, new, patch):
                return (old == initial.digest and new == report['final_sha256'] and
                        b'-initial\n' in patch and b'+'+value.encode() in patch)
            frozen, patch = check_delivery.export(initial, work, target, approve)
            require(patch == target.read_bytes() and
                    check_delivery.rebuild(initial, patch, frozen.digest).digest == report['final_sha256'])
            result.update(patch_sha256=hashlib.sha256(patch).hexdigest(), before=9, after=0)
        elif scenario == 'deny':
            require(report['returncode'] == 0 and report['counts'] == [2, 0, 1]
                    and actions[0]['status'] is None and report['final_sha256'] == initial.digest)
        else:
            require(report['returncode'] != 0 and report['counts'] == [1, 1, 0]
                    and actions[0]['status'] == 9 and report['final_sha256'] == initial.digest)
        return result


def _shell_failure(raw):
    # Only the synthetic controls inspect this classified PostToolUse error.
    # Never forward any free-form observation, script, argument or path.
    try:
        text = json.loads(raw)['tool_response']
        require(type(text) is str)
    except (ValueError, TypeError, KeyError, RecursionError):
        print('R71 SHELL malformed', flush=True)
        return
    labels = {'bubblewrap': 'bwrap', 'bwrap': 'bwrap', 'failed to create': 'create', 'createprocess': 'create',
              'failed to spawn': 'spawn', 'no such file': 'missing', 'not found': 'absent',
              'read-only file system': 'readonly', 'permission denied': 'access', 'operation not permitted': 'denied',
              'sandbox': 'sandbox', 'mount': 'mount', 'session id': 'background', 'unavailable r71': 'helper',
              'syntax error': 'syntax', 'traceback': 'python', 'modulenotfound': 'import',
              'failed to execute': 'exec', 'no space': 'space', 'permission error': 'access',
              'not a directory': 'directory', 'argument list too long': 'arguments',
              '/src': 'workspace', '/tmp': 'temporary', '/proc': 'proc', '/bin/bash': 'bash',
              '/run': 'run', '.git': 'git', '.codex': 'codex', '/usr/bin/python': 'interpreter',
              'unshare': 'namespace', 'network': 'network', 'exec format': 'format'}
    found = {label for signature, label in labels.items() if signature in text.lower()}
    for label in sorted(found or {'unknown' if text else 'empty'}):
        print('R71 SHELL', label, flush=True)
    if point := re.search(r'unavailable R71 operation ([0-9]{1,3}) (-?[0-9]{1,4})', text):
        print('R71 HELPER', *point.groups(), flush=True)


def _diagnose(error):
    # Only statically selected module names and line numbers. Tracebacks
    # and exception messages may contain arbitrary client replies.
    cursor = error
    for _ in range(4):
        if cursor is None:
            return
        kind = type(cursor).__name__
        known = ('TypeError', 'KeyError', 'ValueError', 'TimeoutError', 'RuntimeError', 'SystemExit',
                 'AttributeError', 'IndexError', 'ImportError', 'ModuleNotFoundError', 'StopIteration',
                 'CalledProcessError', 'BrokenPipeError', 'EOFError', 'OSError', 'FileNotFoundError',
                 'PermissionError', 'TimeoutExpired', 'ConnectionResetError', 'ProcessLookupError')
        name = kind if kind in known else 'Unknown'
        if type(cursor) is ValueError and cursor.args == ('Codex did not expose native apply_patch',):
            name = 'NoPatch'
        number = cursor.errno if isinstance(cursor, OSError) else getattr(cursor, 'returncode', None)
        print('R71 ERROR', name, number if type(number) is int else 0, flush=True)
        frame = cursor.__traceback__
        while frame:
            path = Path(frame.tb_frame.f_code.co_filename)
            if path.is_relative_to('/r71') or path.is_relative_to('/src/app/runtime'):
                print('R71 POINT', path.name, frame.tb_lineno, flush=True)
                if path.name == 'codex_session.py' and frame.tb_frame.f_code.co_name == '_complete':
                    _shell_failure(frame.tb_frame.f_locals.get('raw'))
            frame = frame.tb_next
        cursor = cursor.__context__


def _stages(frame, event, arg):
    if event == 'call':
        name = frame.f_code.co_name
        if name in ('_command', '_trial', 'hooks', 'admit', 'pump', '_upstream', 'exchange', 'authorize',
                    '_review', 'shell', 'begin_patch', 'finish_patch', 'isolated', '_complete', 'terminal'):
            path = Path(frame.f_code.co_filename)
            if path.is_relative_to('/r71') or path.is_relative_to('/src/app/runtime'):
                print('R71 STEP', name, flush=True)


if __name__ == '__main__':
    sys.path[:0] = ['/r71', '/src/app/runtime']
    import supervisor
    supervisor.require_guest()
    client = json.loads(Path('/r71/identity.json').read_bytes())['entry']
    for name in ('repair', 'deny', 'budget'):
        print('R71 START', name, flush=True)
        try:
            sys.setprofile(_stages)
            record = control(client, name)
        except BaseException as error:
            _diagnose(error)
            raise SystemExit(1) from None
        finally:
            sys.setprofile(None)
        print('R71 RESULT', json.dumps(record, sort_keys=True, separators=(',', ':')), flush=True)
