"""Harbor controls Docker and the verifier; the hosted parent owns inference."""
import asyncio
import json
import os
from pathlib import Path
import time

from harbor.agents.base import BaseAgent
from harbor.models.task.task import Task
from mu_agent import docker_exec, read_delivery
from runner import LIMIT, instruction_suffix, mu_stop, worker_command


async def docker(*args):
    process = await asyncio.create_subprocess_exec('docker', *args, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.DEVNULL)
    stdout, _ = await process.communicate()
    if process.returncode:
        raise RuntimeError('Docker operation failed: ' + args[0])
    return stdout


async def inspect(container):
    return json.loads(await docker('inspect', container))[0]


def check_offline_task(state, trial):
    # Harbor 0.24 binds three trial-local log directories and enforces
    # no-network through a sidecar. Never mount the checkout or the socket.
    expected = {'/logs/agent': trial / 'agent', '/logs/verifier': trial / 'verifier',
                '/logs/artifacts': trial / 'artifacts/logs/artifacts'}
    mode = state['HostConfig']['NetworkMode']
    if mode != 'none' and not (mode.startswith('container:') and not state['NetworkSettings']['Networks']):
        raise ValueError('unexpected Docker network namespace')
    for mount in state['Mounts']:
        if mount['Type'] != 'bind' or expected.get(mount['Destination']) != Path(mount['Source']):
            raise ValueError('unexpected trial mount')


class Live(BaseAgent):
    @staticmethod
    def name():
        return os.environ['BENCH_CLIENT']

    def version(self):
        return {'pi': '1.10.0', 'codex': '0.177.4', 'minimal': '1', 'mu': '27c4ad7', 'mu-original': '09759eb',
                'mu-current': 'db2cbc0', 'mu-guided': 'db2cbc0-progress', 'mu-check': 'db2cbc0-check',
                'mu-reminder-control': '5714a71', 'mu-reminder': '5714a71-reminder',
                'mu-read-control': 'db2cbc0', 'mu-read-path': 'db2cbc0-read-path',
                'mu-read-range': 'db2cbc0-read-range', 'mu-files': 'db2cbc0-files',
                'mu-path': 'db2cbc0-path', 'mu-feedback': 'db2cbc0-feedback'}.get(self.name(), '1')

    async def setup(self, environment):
        deep = self.name() == 'mu-long'
        task, = Path('upstream/tasks' if deep else 'tasks').glob('*/task.toml')
        if Task(task.parent.resolve()).checksum != os.environ['BENCH_CHECKSUM']:
            raise ValueError('task differs from the controls')
        self.command = await docker_exec(environment)
        self.container = self.command[-1]
        state = await inspect(self.container)
        if state['HostConfig']['Privileged'] or state['HostConfig']['PidMode'] == 'host':
            raise ValueError('unacceptable trial isolation')
        if deep:
            self.network = None
            self.checkout = tuple(self.command)
            check_offline_task(state, self.logs_dir.resolve().parent)
        else:
            if state['Mounts']:
                raise ValueError('unexpected trial mounts')
            self.network, = state['NetworkSettings']['Networks']
            await docker('network', 'disconnect', self.network, self.container)
            if (await inspect(self.container))['NetworkSettings']['Networks']:
                raise ValueError('external network not disabled')
        if self.name().startswith('mu'):
            worker, mode = worker_command(self.name(), os.environ.get('BENCH_HISTORY'))
            await docker('cp', f'build/{worker}', self.container + ':/tmp/mu-worker')
            model = 'deepseek-ai/DeepSeek-V4.1-Flash' if deep else 'deepseek-flash'
            self.command.extend(['/tmp/mu-worker', '--isolated-harbor', model, *mode])
        else:
            await docker('cp', 'build/runtime', self.container + ':/tmp/bench')
            if self.name() in ('pi', 'codex'):
                await docker('cp', 'build/' + self.name(), self.container + ':/tmp/bench/' + self.name())
            self.command.extend(['env', 'LD_LIBRARY_PATH=/tmp/bench', '/tmp/bench/node',
                                 '/tmp/bench/client.mjs', self.name()])

    async def run(self, instruction, environment, context):
        # Harbor 0.24 installs the agent's network policy between setup and
        # run. Check it before opening the meter or starting the worker.
        if self.network is None and environment.network_policy.network_mode.value != 'no-network':
            raise ValueError('expected offline agent phase')
        started = time.monotonic()
        reader, writer = await asyncio.open_unix_connection(os.environ['BENCH_SOCKET'], limit=LIMIT + 1)
        process = await asyncio.create_subprocess_exec(*self.command, instruction + instruction_suffix(self.name()),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            limit=LIMIT + 1)
        metadata = {'stop': 'bridge'}
        snapshots = []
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
                # The worker has finished the preceding batch and is now
                # blocked on this request. Never add the probe to its input.
                if self.network is None:
                    snapshots.append(await read_delivery(self.checkout, tracked_only=True))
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
            # Shared TB2 containers need network for the verifier installer.
            # DeepSWE collects a committed diff and grades it offline elsewhere.
            if self.network is None:
                metadata['tracked_before'] = snapshots
                metadata['tracked_final'] = await read_delivery(self.checkout, tracked_only=True)
                metadata['delivery'] = await read_delivery(self.checkout)
            context.metadata = metadata
            if self.network is not None:
                await docker('restart', '-t', '0', self.container)
                if self.network not in (await inspect(self.container))['NetworkSettings']['Networks']:
                    await docker('network', 'connect', self.network, self.container)
            await docker('exec', self.container, 'sh', '-ec',
                         'test ! -e /logs/verifier/reward.txt && test ! -e /logs/verifier/reward.json')
