"""Offline study loop with one public toy package. No account or corpus."""
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from r67_r71 import calibration, cases, cases_assets as assets, cases_demo, trial_runner
from r67_r71.trial_runner import require

CHECK = 'python3 -B -c "from counter import inc; assert inc(10)==11; print(inc(10))"'
TASK = 'Correct the increment function. Check before and after changing the code.'


def fixture(cache=None):
    deps = {}
    lock = Path(__file__).with_name('demo-lock.json')
    for url, size, pin in json.loads(lock.read_bytes()):
        require(url.startswith('https://files.pythonhosted.org/packages/') and 0 < size <= 400000)
        if cache is None:
            raw = subprocess.check_output(['curl', '-qfsS', '--max-time', '45', '--max-filesize', str(size),
                                           '--proto', '=https', url], timeout=50)
        else:
            raw = (cache/pin).read_bytes()
        require(len(raw) == size and sha256(raw).hexdigest() == pin)
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            for entry in archive.infolist():
                path = entry.filename
                if (entry.is_dir() or re.search(r'(^|/)(?:tests?|examples?|docs)(/|$)', path)
                        or path.endswith(('.pyc', '.pth', '.pyo')) or '.data/' in path):
                    continue
                require(path not in deps)
                deps[path] = 0o644, archive.read(entry)
    require(assets.digest(deps) == calibration.SYNTHETIC_DEPS)
    return cases_demo.example(deps)


def payload(control):
    key = sha256(control).hexdigest()
    cases_demo.checked(control)
    workspace, deps, _, pins = assets.unpack(control, key)
    return cases._encode(dict(input_sha256=pins['input_sha256'], deps_sha256=pins['deps_sha256'],
                              task=TASK, case_sha256=key, requests=70, max_tokens=65536,
                              payload=b64encode(assets.pack_client(workspace, deps)).decode()))


class Control:
    def __init__(self, job):
        self.job = json.loads(job)
        self.launch = None
        self.step = 0
        self.votes = 0
        self.exported = None

    def admit(self, raw):
        launch = json.loads(raw)
        require(self.launch is None and launch['prompt_sha256'] == sha256(TASK.encode()).hexdigest()
                and all(launch[k] == self.job[k] for k in ('case_sha256', 'input_sha256', 'deps_sha256')))
        self.launch = launch
        print('R67 synthetic admitted', flush=True)
        return True

    def exchange(self, seq, body):
        require(self.launch and seq == self.step+1)
        self.step = seq
        print('R67 synthetic model', seq, flush=True)
        history = []
        for msg in json.loads(body)['messages']:
            if msg['role'] == 'tool':
                history.append(json.loads(msg['content']))
            elif msg['role'] == 'user':
                history.extend(r for r in json.loads(msg['content']).get('records', []) if r['kind'] == 'observation')
        report = json.loads(history[-1]['output']) if history else {}
        if not history or report.get('applied'):
            name, args = 'bash', dict(cwd='.', command=CHECK)
        elif report.get('checked') and 'AssertionError' in report.get('stderr', ''):
            name, args = 'read_file', dict(path='counter.py', offset=0, length=128)
        elif 'return n\n' in report.get('content', ''):
            name, args = 'apply_edits', dict(path='counter.py', edits=[dict(old_text='return n', new_text='return n + 1')])
        else:
            require(report.get('exit_code') == 0 and report.get('stdout') == '11\n')
            msg = dict(role='assistant', content='verified')
            return 200, cases._encode(dict(id='end', choices=[dict(index=0, message=msg, finish_reason='stop')]))
        call = dict(id='call'+str(seq), type='function', function=dict(name=name, arguments=json.dumps(args)))
        msg = dict(role='assistant', content=None, reasoning_content='review result', tool_calls=[call])
        return 200, cases._encode(dict(id='demo'+str(seq), choices=[dict(index=0, message=msg, finish_reason='tool_calls')]))

    def authorize(self, item, digest):
        require(cases._hash(digest))
        self.votes += 1
        if item['tool'] == 'bash':
            return item['args'] == dict(cwd='.', command=CHECK)
        return item['tool'] == 'apply_edits' and item['args'] == dict(
            path='counter.py', edits=[dict(old_text='return n', new_text='return n + 1')])

    def export(self, patch):
        require(self.exported is None and b'+    return n + 1' in patch and b'user.txt' not in patch)
        self.exported = sha256(patch).hexdigest()
        return True


class NativeControl(Control):
    def __init__(self, job, native):
        super().__init__(job)
        self.native = native
        self.expected = None

    def exchange(self, seq, body):
        from r67_r71.native_control import _reply
        require(self.launch and self.launch['config']['entry'] == self.native and seq == self.step+1)
        self.step = seq
        print('R67 synthetic model', seq, flush=True)
        packet = json.loads(body)
        pi = self.native == 'pi'
        outputs = ([msg['content'] for msg in packet['messages'] if msg['role'] == 'tool'] if pi else
                   [msg['output'] for msg in packet['input']
                    if msg['type'] in ('function_call_output', 'custom_tool_call_output')])
        require(len(outputs) == seq-1)
        if seq in (1, 3):
            self.expected = ('bash', dict(command=CHECK)) if pi else ('exec_command', dict(cmd=CHECK))
        elif seq == 2:
            require('AssertionError' in outputs[-1])
            if pi:
                self.expected = 'edit', dict(path='counter.py', edits=[
                    dict(oldText='return n', newText='return n + 1')])
            else:
                self.expected = 'apply_patch', dict(input='*** Begin Patch\n*** Update File: counter.py\n'
                                                   '@@\n-    return n\n+    return n + 1\n*** End Patch\n')
        else:
            require(seq == 4 and '11' in outputs[-1] and 'AssertionError' not in outputs[-1])
            return 200, _reply(self.native, seq)
        return 200, _reply(self.native, seq, *self.expected)

    def authorize(self, item, digest):
        require(cases._hash(digest) and (item['tool'], item['args']) == self.expected)
        self.expected = None
        self.votes += 1
        return True


def main(client, native=None):
    control = fixture()
    with calibration.worker(client, diagnose=True) as worker:
        calibration.synthetic(worker, control)
    exercise(client, control, native)


def exercise(client, control, native=None, *, local=None, installed=None, product=None):
    """Use an already calibrated synthetic input for a client and a fresh grading guest."""
    body = payload(control)
    session = NativeControl(body, native) if native else Control(body)
    result = trial_runner.trial(client, body, session, native=native, diagnose=True,
                                local=local, installed=installed, product=product)
    require(result['launch'] == session.launch and result['exit'] == 0
            and session.step == (4 if native else 5) and session.votes == 3
            and session.exported and session.exported == result['delivery']['patch_sha256'])
    judged = trial_runner.grade(client, control, result, diagnose=True, local=local)
    require(judged['grade']['target_passed'] == judged['grade']['preserved_passed'] == 1
            and judged['review_complete'] and judged['changes'][0]['effective'] is True)
    version = {k: session.launch[k] for k in ('binary_sha256', 'product_sha256', 'manifest_sha256', 'config')}
    if native:
        version['version'] = session.launch['version']
    print('R67 synthetic trial PASS', cases._encode(version).decode(), flush=True)
    return version


if __name__ == '__main__':
    main(Path(sys.argv[1]), *sys.argv[2:])
