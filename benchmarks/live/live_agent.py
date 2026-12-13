"""Harbor controls Docker and the verifier; the hosted parent owns inference."""
import asyncio
import json
import os
from pathlib import Path
import time

from harbor.agents.base import BaseAgent
from harbor.models.task.task import Task
from mu_agent import docker_exec

LIMIT = 1048576
NOTICE = ('\n\nWork autonomously in this disposable offline container.{turns} '
          'Implement the requested changes and verify them locally before finishing. Stay within the task. '
          'Do not access the grader, reference answers, credentials, agent runtime or logs.')


async def docker(*args):
    process = await asyncio.create_subprocess_exec('docker', *args, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.DEVNULL)
    stdout, _ = await process.communicate()
    if process.returncode:
        raise RuntimeError('Docker operation failed: ' + args[0])
    return stdout


async def inspect(container):
    return json.loads(await docker('inspect', container))[0]


def mu_stop(result):
    if result['session_error'] == 3:
        return 'budget'
    if result['host_error'] or result['session_error']:
        return 'host'
    return {0: 'complete', 1: 'refusal', 2: 'cancelled', 3: 'model',
            4: 'budget', 5: 'capacity'}.get(result['finish'], 'kernel')


class Live(BaseAgent):
    @staticmethod
    def name():
        return os.environ['BENCH_CLIENT']

    def version(self):
        return {'pi': '1.10.0', 'minimal': '1', 'mu': '27c4ad7'}.get(self.name(), '1')

    async def setup(self, environment):
        task, = Path('tasks').glob('*/task.toml')
        if Task(task.parent.resolve()).checksum != os.environ['BENCH_CHECKSUM']:
            raise ValueError('task differs from the controls')
        self.command = await docker_exec(environment)
        self.container = self.command[-1]
        state = await inspect(self.container)
        if state['Mounts'] or state['HostConfig']['Privileged'] or state['HostConfig']['PidMode'] == 'host':
            raise ValueError('unacceptable trial isolation')
        self.network, = state['NetworkSettings']['Networks']
        await docker('network', 'disconnect', self.network, self.container)
        if (await inspect(self.container))['NetworkSettings']['Networks']:
            raise ValueError('external network not disabled')
        if self.name().startswith('mu'):
            mode = [self.name()] if self.name() in ('mu-keep', 'mu-adaptive') else []
            worker = 'mu-worker' if self.name() == 'mu' else self.name()
            if mode:
                worker = 'mu-memory'
            await docker('cp', f'build/{worker}', self.container + ':/tmp/mu-worker')
            self.command.extend(['/tmp/mu-worker', '--isolated-harbor', 'deepseek-flash', *mode])
        else:
            await docker('cp', 'build/runtime', self.container + ':/tmp/bench')
            if self.name() == 'pi':
                await docker('cp', 'build/pi', self.container + ':/tmp/bench/pi')
            self.command.extend(['env', 'LD_LIBRARY_PATH=/tmp/bench', '/tmp/bench/node',
                                 '/tmp/bench/client.mjs', self.name()])

    async def run(self, instruction, environment, context):
        started = time.monotonic()
        reader, writer = await asyncio.open_unix_connection(os.environ['BENCH_SOCKET'], limit=LIMIT + 1)
        # Conceal the allowance in both budget arms, so even the first prompt is identical.
        turns = '' if self.name() in ('mu-20', 'mu-40') else ' You have up to 20 model turns.'
        process = await asyncio.create_subprocess_exec(*self.command, instruction + NOTICE.format(turns=turns),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            limit=LIMIT + 1)
        metadata = {'stop': 'bridge'}
        try:
            while line := await process.stdout.readline():
                packet = json.loads(line)
                if 'dispatches' in packet:
                    metadata = packet
                    if self.name().startswith('mu'):
                        metadata['stop'] = mu_stop(packet)
                    if await process.wait() and metadata['stop'] == 'complete':
                        metadata['stop'] = 'client_exit'
                    break
                writer.write(line)
                await writer.drain()
                reply = await reader.readline()
                if not reply:
                    break
                process.stdin.write(reply)
                await process.stdin.drain()
        finally:
            writer.close()
            if process.returncode is None:
                process.kill()
                await process.wait()
            metadata['agent_ms'] = round((time.monotonic() - started) * 1000)
            context.metadata = metadata
            # Keep workspace changes but terminate all agent processes before
            # restoring the network needed by the upstream verifier installer.
            await docker('restart', '-t', '0', self.container)
            if self.network not in (await inspect(self.container))['NetworkSettings']['Networks']:
                await docker('network', 'connect', self.network, self.container)
            await docker('exec', self.container, 'sh', '-ec',
                         'test ! -e /logs/verifier/reward.txt && test ! -e /logs/verifier/reward.json')
