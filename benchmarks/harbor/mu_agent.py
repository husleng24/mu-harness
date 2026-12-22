"""Secret-free Harbor smoke test of the production Task/Host/tools and chat path."""
import asyncio
import json
import re
import shlex
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.constants import MAIN_SERVICE_NAME
from harbor.environments.docker.docker import DockerEnvironment, _sanitize_docker_compose_project_name


async def docker_exec(env):
    # Harbor 0.28's exec() does not expose interactive stdin. Look up only the
    # current trial's main service, never a container ID supplied by the task.
    if not isinstance(env, DockerEnvironment):
        raise ValueError('this transport requires Harbor Docker')
    project = _sanitize_docker_compose_project_name(env.session_id)
    ps = await asyncio.create_subprocess_exec(
        'docker', 'ps', '-q', '--no-trunc', '--filter', f'label=com.docker.compose.project={project}',
        '--filter', f'label=com.docker.compose.service={MAIN_SERVICE_NAME}', stdout=asyncio.subprocess.PIPE)
    stdout, _ = await ps.communicate()
    container = stdout.decode().strip()
    if ps.returncode or not re.fullmatch('[0-9a-f]{64}', container):
        raise RuntimeError('expected exactly one running main service')
    command = ['docker', 'exec', '-i']
    if env.default_user is not None:
        command += ['--user', str(env.default_user)]
    if env.task_env_config.workdir:
        command += ['--workdir', env.task_env_config.workdir]
    return command + [container]


async def read_delivery(command, *, tracked_only=False):
    """Observe Git at rest between model calls or on exit, without exporting paths."""
    import tomllib

    task, = Path('upstream/tasks').glob('*/task.toml')
    base = tomllib.loads(task.read_text())['metadata']['base_commit_hash']
    if not re.fullmatch('[0-9a-f]{7,40}', base):
        raise ValueError('unexpected base commit')
    script = Path(__file__).with_name('delivery.sh').read_text()
    probe = await asyncio.create_subprocess_exec(
        *command, 'bash', '-c', script, 'delivery', base, 'tracked' if tracked_only else 'normal',
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    output, _ = await probe.communicate()
    if probe.returncode or output not in (b'clean\n', b'pending\n', b'committed\n', b'both\n'):
        return 'unknown'
    return output.decode().strip()


def feedback(request):
    """No answer table or private state: derive the edit only from the observed file."""
    results = [json.loads(m['content']) for m in request['messages'] if m['role'] == 'tool']
    if any(item['status'] != 'ok' for item in results):
        raise ValueError('tool did not succeed')
    outputs = [json.loads(item['output']) for item in results]
    if not outputs:
        calls = [('read_file', dict(path='value.txt', offset=0, length=64))]
    elif len(outputs) == 1:
        old = outputs[0]['content']
        new = f'{int(old) + 1}\n'
        calls = [('apply_edits', dict(path='value.txt', edits=[dict(old_text=old, new_text=new)])),
                 ('write_file', dict(path='report.txt', content=new, overwrite=False))]
    elif len(outputs) == 3 and outputs[1]['applied'] and outputs[2]['applied']:
        calls = [('bash', dict(cwd='.', command='cmp value.txt report.txt'))]
    elif len(outputs) == 4 and outputs[-1]['exit_code'] == 0:
        calls = []
    else:
        raise ValueError('unexpected feedback sequence')
    message = dict(role='assistant', content=None if calls else 'Files match.')
    if calls:
        message['tool_calls'] = [dict(type='function', id=f'call_{len(outputs)}_{i}',
                                      function=dict(name=name, arguments=json.dumps(args)))
                                 for i, (name, args) in enumerate(calls)]
    return dict(id=f'reply_{len(outputs)}', choices=[dict(index=0, message=message,
                                                         finish_reason='tool_calls' if calls else 'stop')])


class MuFixture(BaseAgent):
    @staticmethod
    def name():
        return 'mu-fixture'

    def version(self):
        return '1'

    async def setup(self, environment):
        await environment.upload_file(Path('build/mu-worker').resolve(), '/tmp/mu-worker')
        if (await environment.exec('chmod 755 /tmp/mu-worker')).return_code:
            raise RuntimeError('failed to install worker')

    async def run(self, instruction, environment, context):
        command = await docker_exec(environment) + ['/tmp/mu-worker', '--isolated-harbor', 'fixture', instruction]
        process = await asyncio.create_subprocess_exec(*command, stdin=asyncio.subprocess.PIPE,
                                                        stdout=asyncio.subprocess.PIPE, limit=262145)
        try:
            for turn in range(5):
                line = await process.stdout.readline()
                if not line:
                    raise RuntimeError('worker stopped before returning a result')
                packet = json.loads(line)
                if 'dispatches' in packet:
                    context.metadata = packet
                    if turn != 4 or await process.wait() or packet != dict(
                            dispatch_limit=20, dispatches=4, observations=4, tool_errors=0, denied=0, session_error=0, host_error=0, finish=0,
                            invalid=0, truncated=0, nonzero=0, launch=0, timeouts=0, summary_dispatches=0,
                            proposed=4, validated=4, authorized=4, executed=4, steps=8, last_request_id=8,
                            incomplete=0, signals=0, not_started=0, tool_cleanup=0, cleanup_failed=0,
                            observation_missing=0, chat_error='none', outcomes=['ok', 'replaced', 'replaced', 'ok']):
                        raise RuntimeError('unexpected Host completion')
                    return
                if turn == 4:
                    raise ValueError('fixture exceeded its request budget')
                process.stdin.write(json.dumps(feedback(packet)).encode() + b'\n')
                await process.stdin.drain()
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()


class MinimalFixture(BaseAgent):
    @staticmethod
    def name():
        return 'minimal-fixture'

    def version(self):
        return '1'

    async def setup(self, environment):
        await environment.upload_file(Path(__file__).with_name('clients.mjs'), '/tmp/clients.mjs')

    async def run(self, instruction, environment, context):
        command = shlex.join(['node', '/tmp/clients.mjs', self.name().split('-')[0], instruction])
        result = await environment.exec(command, timeout_sec=60)
        if result.return_code:
            raise RuntimeError(f'{self.name()} failed: {(result.stderr or result.stdout or "")[-512:]}')
        context.metadata = json.loads(result.stdout)


class PiFixture(MinimalFixture):
    @staticmethod
    def name():
        return 'pi-fixture'

    def version(self):
        return '1.10.0'
