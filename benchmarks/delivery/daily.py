"""Local, disconnected daily-task trials. Requires explicit per-study authorization."""
from contextlib import nullcontext
import gzip
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'benchmarks'))
from clients import daily_model as dm
from r67_r71 import local_platform, trial_console, trial_runner, native_image


def probe():
    with dm.Session(dm.DIRECTORY, 'probe', dm.PROBE, os.environ['MU_DEEPSEEK_API_KEY']) as session:
        result = json.loads(session.exchange(1, dm.service.probe('chat', dm.POLICY)))
        if result['choices'][0]['message']['content'].strip() != 'READY':
            raise ValueError('protocol check failed')
        print(session.receipts)


BASE = '0159454a005ca7537c126b48b707daa84f295219'
MATRIX = trial_runner.matrix
TASKS = {
    'P0': 'After an edit conflict, even a successful correction can fail to reach delivery in the experiment. '
          'Find the cause, fix it, and add regression coverage.',
    'A1': 'If a wrapper passes --steps 2 and a user also passes --steps 100, μ quietly takes the larger limit. '
          'Reject repeated --steps or --requests within one invocation, even for identical values, before starting work. '
          'Keep allowing a single explicit limit to override the workbench defaults. Add regression tests.',
    'A2': 'Reject impossible restricted changes in the desktop client with an explanatory Stopped before guest launch. '
          'Match the repository transition rules for exact and unique sources, nonempty pairs, destination aliases/'
          'prefixes and total file slots in both profiles. Preserve valid sibling additions, renames and deletions. '
          'Add regression tests.',
    'A3': 'I need to tell from mu run stderr why a run stopped, especially when it refused, exhausted its budget '
          'or failed during authorization. Include readable outcome and failure-stage names while retaining the '
          'current machine-readable data, stdout and exit codes. A completed model turn must not imply independent '
          'verification. Add regression tests.',
    'B1': 'Show why apply_edits conflicted in CLI and workbench activity. Append error=<reason> edit_index=<one-based '
          'index> to the observed line for genuine no_match, multiple_matches, or overlapping_edits errors. Do not '
          'disclose arguments, preview text or arbitrary errors, or infer conflicts from invalid metadata, writes, '
          'success or denial. Keep applied/replacement facts and the delivery receipt reader compatible with both '
          'old and new lines. Add regression tests.',
    'B2': 'A final answer printed by mu run can visually reverse a filename using invisible direction controls. '
          'Make those controls visible in terminal output while keeping ordinary multilingual text, emoji, newlines '
          'and tabs readable. Preserve existing escaping of control bytes. Add regression coverage.',
    'B3': 'Home and End do nothing in the workbench when my terminal sends ESC [ 7 ~ and ESC [ 8 ~. Make these '
          'variants behave like the existing Home and End, even when split across reads. Keep unknown sequences '
          'inert and preserve paste handling. Add regression tests.',
}
CONTEXT = (' Work in the supplied source snapshot. Preserve user changes. Use /tmp for build outputs. '
           'Run relevant checks after your last change. Leave the patch in the workspace, without a commit. '
           'Report the changes, checks and anything unverified.')
MU = 'dcabd501f72478a5a326d7854edc6b360ff11e072d131d65d357d15319b4bfcc'
MINI = dm.DIRECTORY/'mini-wheels'


def inputs(label):
    # Use Git objects, excluding any in-progress solution and all private study material.
    raw = subprocess.check_output(['git', 'archive', BASE, '--', 'CMakeLists.txt', 'AGENTS.md',
            'README.md', 'adapters', 'app', 'cmake', 'env', 'examples', 'host', 'include',
            'mukernel', 'scripts', 'tests', 'third_party', 'docs', 'benchmarks'], cwd=ROOT)
    selected = {}
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        for item in tar:
            path = Path(item.name)
            if not item.isfile():
                continue
            # Preserve the P0 diagnostic snapshot, including its missing env/evidence sources.
            if (label == 'P0' or path.parts[0] in ('benchmarks','docs')) and (
                    {'evidence', 'acceptance', 'assets'} & set(path.parts)):
                continue
            if path.parts[0] == 'docs' and path.name in ('implementation-plan.md', 'optimization-log.md'):
                continue
            if path.suffix in ('.jsonl', '.csv', '.log', '.png', '.gz'):
                continue
            data = tar.extractfile(item).read()
            if dm.service._PRIVATE.search(data):
                continue
            selected[item.name] = (0o100755 if item.mode & 0o111 else 0o100644, data)
    if label != 'P0':
        sources = subprocess.check_output(['git', 'ls-tree', '-r', '--name-only', BASE, '--',
                'app', 'adapters', 'env', 'mukernel', 'host', 'include', 'tests', 'third_party'],
                cwd=ROOT, text=True).splitlines()
        if not set(sources) <= selected.keys():
            raise ValueError('incomplete product source')
    return selected


def encoded(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':')).encode()


def boot(job, source, adapter):
    local, client = local_platform.tools(ROOT/'docs/acceptance/r67-r71')
    pin = next(k for k, name in map(str.split, (trial_runner.AMD64/'alpine.lock').read_text().splitlines())
               if name == 'vmlinuz-virt')
    kernel = MATRIX.launch.checked(client/'inputs/vmlinuz-virt', pin)
    paths = ['benchmarks/r67_r71/model_wire.py', 'benchmarks/r67_r71/trial_console.py',
             'benchmarks/delivery/daily_guest.py']
    paths.extend('app/runtime/'+name+'.py' for name in (
        'check_delivery', 'check_channel', 'check_launch', 'check_execution', 'client', 'supervisor'))
    if job['agent'] in ('pi', 'mini'):
        paths.append('benchmarks/clients/'+('daily_pi' if job['agent']=='pi' else 'mini_client')+'.py')
    support = {s: (0o100644, (ROOT/s).read_bytes()) for s in paths}
    with local.image(MATRIX.boot, kernel, client) as (args, folder, stream, _):
        # Keep the same newc bytes on boot without staging a half-GiB file.
        with gzip.GzipFile(fileobj=stream, mode='wb', compresslevel=1, mtime=0) as image:
            _, seen = MATRIX.base_image(image, support, trial_runner.inventory(support), client)
            tail = MATRIX.launch.Initramfs(image)
            tail.seen = seen
            for name, (mode, data) in source.items():
                tail.add('input/'+name, mode, data)
            if job['agent'] == 'mu':
                binary = MATRIX.launch.checked(dm.DIRECTORY/'mu-study', MU)
                tail.add('mu-study', 0o100755, binary)
            elif job['agent'] == 'pi':
                from clients import daily_pi
                native_image.install(tail, client/'cache', 'pi')
                for name, (mode, data) in daily_pi.assets().items():
                    tail.add(name.lstrip('/'), mode, data)
            elif job['agent'] == 'mini':
                from clients import mini_client
                for name, (mode, data) in mini_client.install(MINI).items():
                    tail.add(name.lstrip('/'), mode, data)
            elif job['agent'] == 'verify':
                check = job['check']+'.py'
                tail.add('check/'+check, 0o100644, Path(__file__).with_name('daily_checks').joinpath(check).read_bytes())
                tail.add('check/test_run.c', *source['tests/test_run.c'])
            else:
                raise ValueError('unsupported client')
            tail.add('job', 0o100755, b'#!/bin/sh\nexec /usr/bin/python3 -IBS /src/benchmarks/delivery/daily_guest.py\n')
            tail.add('suite', 0o100644, b'daily\n')
            tail.add('trial', 0o100600, encoded(job))
            tail.add('privileged', 0o100600)
            tail.finish()
        stream.flush()
        raw, _ = trial_runner._console(args, folder, stream.fileno(), local,
                adapter.serve, timeout=1980, diagnose=None if adapter.session else "daily")
    receipt = json.loads(raw)
    if not receipt['cleanup']['ok']:
        raise ValueError('guest not closed')
    return receipt


class Trial:
    def __init__(self, job, session):
        self.job, self.session = job, session
        self.log = []
        self.start = time.monotonic()

    def serve(self, reader, writer, deadline):
        # No publication channel. Even a startup failure must return its own
        # diagnostic and cleanup receipt without inventing a model exchange.
        wire = trial_console._Stream(reader.fileno(), writer.fileno(), deadline)
        os.set_blocking(wire.reader, False)
        os.set_blocking(wire.writer, False)
        _, raw = wire.receive(1, b'a')
        if not self.admit(raw):
            raise ValueError('wrong task')
        wire.send(1, b'A', b'yes')
        for seq in range(2, 73):
            kind, data = wire.receive(seq, b'mr')
            if kind == b'r':
                wire.send(seq, b'R', b'yes')
                return data
            wire.send(seq, b'M', self.exchange(seq-1, data)[1])
        raise ValueError('too many messages')

    def admit(self, data):
        print('guest ready', self.job['agent'], flush=True)
        self.start = time.monotonic()
        return json.loads(data) == self.job

    def exchange(self, seq, body):
        if self.session:
            reply = self.session.exchange(seq, body)
            message = json.loads(reply)['choices'][0]['message']
            calls = [a['function'] for a in message.get('tool_calls', [])]
            tools = [a['name'] for a in calls]
            # Retain only proposals and structural context, never model reasoning.
            history = json.loads(body)['messages']
            event = dict(seq=seq, tools=tools, elapsed=round(time.monotonic()-self.start, 3),
                         calls=calls, roles=[m['role'] for m in history], size=len(body))
            self.log.append(event)
            with (dm.DIRECTORY/(self.session.position+'.jsonl')).open('ab') as log:
                log.write(encoded(event)+b'\n')
            print(seq, tools, self.session.cost_units / dm.CNY, flush=True)
            return 200, reply
        # A second process must see the file created by the first.
        checkpoint = self.job.get('checkpoint')
        last = 7 if checkpoint else 3
        cmd = ('printf one > state.txt && echo created' if seq == 1 else
               'test "$(cat state.txt)" = one && echo confirmed'+str(seq))
        if seq == last and self.job['agent']=='mini':
            cmd = 'echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT'
        if seq > 1:
            history = json.loads(body)['messages']
            feedback = history[-1]
            if checkpoint and seq == 6:
                if [m['role'] for m in history] != ['system', 'user', 'user']:
                    raise ValueError('missing checkpoint after five groups')
                feedback = json.loads(feedback['content'])['records'][-1]
                observed = feedback['output']
            elif feedback['role'] == 'tool' and seq <= last:
                observed = feedback['content']
            else:
                raise ValueError('missing shell observation')
            wanted = 'created' if seq == 2 else 'confirmed'+str(seq-1)
            if wanted not in observed:
                raise ValueError('missing shell feedback')
        msg = dict(role='assistant', content='done', reasoning_content='offline fixture')
        action = seq < last or self.job['agent']=='mini'
        if action:
            tools = {t['function']['name']: t['function'] for t in json.loads(body)['tools']}
            args = dict(command=cmd)
            if 'cwd' in tools['bash']['parameters'].get('required', []):
                args['cwd'] = '.'
            msg.update(content=None, tool_calls=[dict(id='call_'+str(seq), type='function',
                       function=dict(name='bash', arguments=json.dumps(args)))])
        return 200, encoded(dict(id='reply'+str(seq), model='deepseek-flash', object='chat.completion',
             created=int(time.time()), choices=[dict(index=0, message=msg, finish_reason='tool_calls' if action else 'stop')],
             usage=dict(prompt_tokens=10, completion_tokens=5, total_tokens=15,
                        prompt_cache_hit_tokens=2, prompt_cache_miss_tokens=8)))


def job_for(position, source, *, live):
    label, agent = position.split('-')
    if label not in TASKS or agent not in ('mu', 'mini', 'pi', 'old') or (agent == 'old' and label[0] != 'B'):
        raise ValueError('unexpected study position')
    task = TASKS[label]+CONTEXT if live else 'Make and check a change.'
    if live and label != 'P0':
        task += ' The offline Linux snapshot has no .git directory. Follow AGENTS.md. Use python3 -B for tests.'
    job = dict(agent='mu' if agent == 'old' else agent, task=task,
               tree=sha256(encoded(trial_runner.inventory(source))).hexdigest())
    if label[0] == 'B' and agent == 'mu':
        job['checkpoint'] = True
    return job


def run(position, *, live):
    source = inputs(position.split('-')[0]) if live else {'state.txt': (0o100644, b'zero\n')}
    job = job_for(position, source, live=live)
    context = dm.Session(dm.DIRECTORY, position, job['task'], os.environ['MU_DEEPSEEK_API_KEY']) if live else nullcontext()
    with context as session:
        adapter = Trial(job, session)
        receipt = boot(job, source, adapter)
        if live:
            receipt.update(job=job, log=adapter.log, usage=session.usage, requests=session.requests,
                           cost_units=session.cost_units)
            with (dm.DIRECTORY/(position+'.json')).open('xb') as out:
                out.write(encoded(receipt))
        else:
            print('Offline patch reconstructed:', bool(receipt['patch']))
            if receipt['exit'] or '+one' not in receipt['patch']:
                raise ValueError('offline control failed')
        print(position, receipt['exit'], receipt['seconds'], len(receipt['patch']), flush=True)


def grade(position):
    label = position.split('-')[0]
    if label not in TASKS or label == 'P0':
        raise ValueError('unknown check')
    source = inputs(label)
    tree = sha256(encoded(trial_runner.inventory(source))).hexdigest()
    job = dict(agent='verify', check=label.lower(), tree=tree)
    if position != label:
        candidate = json.loads((dm.DIRECTORY/(position+'.json')).read_bytes())
        if (not candidate['patch'] or candidate.get('export_error') or not candidate['cleanup']['ok']
                or candidate['job'] != job_for(position, source, live=True)):
            raise ValueError('no reconstructible candidate')
        job.update({key: candidate[key] for key in ('initial', 'final', 'patch')})
    receipt = boot(job, source, Trial(job, None))
    if (receipt['export_error'] or receipt['initial'] != receipt['final'] or
            receipt['initial'] != job.get('final', receipt['initial'])):
        raise ValueError('unverified tree')
    with (dm.DIRECTORY/(position+'.grade.json')).open('xb') as out:
        out.write(encoded(receipt))
    print(position, receipt['exit'], receipt['seconds'], ascii(receipt['diagnostic'][-650:]))


if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1:] == ['probe']:
        probe()
    elif len(sys.argv) == 3 and sys.argv[1] in ('offline', 'live'):
        run(sys.argv[2], live=sys.argv[1] == 'live')
    elif len(sys.argv) == 3 and sys.argv[1] == 'grade':
        grade(sys.argv[2])
    else:
        raise SystemExit('expected probe, offline POSITION, live POSITION or grade POSITION')
