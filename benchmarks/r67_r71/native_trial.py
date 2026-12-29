"""One official R71 trial. The serial controller alone may receive the private evidence."""
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
if __name__ == '__main__':
    sys.path[:0] = [str(ROOT/'app/runtime'), '/r71', str(ROOT/'benchmarks')]

from r67_r71 import native_console, native_guest, trial_guest as common
from r67_r71 import cases, cases_assets, trial_console
from check_execution import freeze
import supervisor

require = common.require


class Recorder(native_console.Console):
    """Observe existing client and tool boundaries. Never invent a result for a missing callback."""
    def __init__(self, client, task, session, work, initial, *, max_tokens, requests):
        self.changes = common._Changes(work, initial)
        self.observations, self._pending = [], {}
        self._recorded, self._size = 0, 0

        def authorize(item, digest):
            args = cases._encode(item['args']).decode()
            self._proposal = dict(request=item['request'], tool=item['tool'], arguments=args)
            return session.authorize(item, digest)

        super().__init__(client, task, session.exchange, authorize, max_tokens=max_tokens, requests=requests)

    def _boundary(self):
        # Both client adapters serialize a write before any subsequent
        # callback. A mkdir and writeFile are one native write proposal.
        if self._recorded < len(self.votes):
            vote = self.votes[-1]
            if vote['mode'] == 'write':
                self.changes.observe(dict(kind='result', request=vote['request'],
                                          after_sha256=freeze(self.changes.work).digest))
            self._recorded += 1

    def vote(self, raw, digest):
        self._boundary()
        require(self.changes.current.digest == digest)
        mode = super().vote(raw, digest)
        vote = self.votes[-1]
        require(self._proposal['request'] == vote['request'] and vote['key'] not in self._pending)
        self._pending[vote['key']] = self._proposal
        return mode

    def post(self, body, observations):
        self._boundary()
        # Keep the exact rendering also checked by Batch.check_feedback,
        # including the native CLI's status or truncation messages.
        if self._pending:
            packet = json.loads(body.decode(), object_pairs_hook=cases._unique)
            if self.client == 'pi':
                outputs = ((m['tool_call_id'], m['content']) for m in packet['messages'] if m['role'] == 'tool')
            else:
                outputs = ((m['call_id'], m['output']) for m in packet['input']
                           if m['type'] in ('function_call_output', 'custom_tool_call_output'))
            for key, text in outputs:
                if key not in self._pending:
                    continue
                require(type(text) is str and native_console.v.object_digest(text) == observations[key])
                record = dict(self._pending.pop(key), output=text)
                self._size += len(cases._encode(record))
                require(self._size <= trial_console.RECEIPT)
                self.observations.append(record)
            require(not self._pending)
        return super().post(body, observations)

    def finish(self, session, report):
        self._boundary()
        super().finish(session, report)
        require(len(self._pending) == report['unobserved'])


def admission(job, initial, launch):
    pin = launch['version']
    require(pin['entry'] in ('pi', 'codex') and launch['initial_sha256'] == initial.digest == job['input_sha256']
            and launch['task_sha256'] == common._digest(job['task'].encode())
            and launch['requests'] == job['requests'] and launch['max_tokens'] == job['max_tokens']
            and launch['timeout_ms'] == 120000)
    manifest = native_guest._binary('/manifest.json')
    workspace = cases._digest([os.urandom(32).hex(), initial.identity, initial.stamps, initial.digest])
    config = dict(entry=pin['entry'], model='deepseek-flash', effort='high', requests=job['requests'],
                  max_tokens=job['max_tokens'], timeout_ms=launch['timeout_ms'])
    version = dict(pin, executor_sha256=cases._digest([manifest, pin['adapter_sha256']]))
    return dict(case_sha256=job['case_sha256'], input_sha256=initial.digest, deps_sha256=job['deps_sha256'],
                prompt_sha256=launch['task_sha256'], config=config, version=version,
                binary_sha256=pin['binary_sha256'], product_sha256=pin['binary_sha256'],
                manifest_sha256=manifest, workspace_sha256=workspace,
                channel_sha256=cases._digest([workspace, manifest, config, version]))


def run(client, job, work, initial, session, deadline):
    supervisor.require_guest()
    task = job['task'].encode()
    recorder = Recorder(client, task, session, work, initial, max_tokens=job['max_tokens'], requests=job['requests'])
    launch = None

    def admit(candidate):
        nonlocal launch
        require(launch is None and candidate['version']['entry'] == client)
        launch = admission(job, initial, candidate)
        return session.admit(cases._encode(launch))

    start = time.monotonic_ns()
    result = native_guest.run(client, work, task, recorder, deadline, admit=admit)
    final = freeze(work)
    require(launch and result.pop('launch')['version']['entry'] == client
            and result['final_sha256'] == final.digest == recorder.changes.current.digest)
    rc = result.pop('returncode')
    result.update(schema='mu-native-1', client=client, completed=rc == 0, initial_sha256=initial.digest,
                  task_sha256=job['case_sha256'], prompt_sha256=launch['prompt_sha256'])
    delivery = common._delivery(work, initial, final, start, session)
    receipt = cases._encode(dict(launch=launch, exit=rc, trace=result, observations=recorder.observations,
                                 changes=recorder.changes.rows, delivery=delivery))
    require(len(receipt) <= trial_console.RECEIPT)
    return receipt


def main():
    supervisor.require_guest()
    require(sys.flags.isolated and ROOT == Path('/src') and Path('/suite').read_bytes() == b'r71\n')
    client = json.loads(Path('/r71/identity.json').read_bytes(), object_pairs_hook=cases._unique)['entry']
    require(client in ('pi', 'codex'))
    path = Path('/trial')
    job, files, deps = common.unpack(cases._read_bytes(path, cases_assets.PAYLOAD_LIMIT))
    path.unlink()
    deadline = time.monotonic()+10800
    with trial_console.open_peer(deadline) as session:
        with common._task(job, files, deps) as (work, _, initial):
            # Native clients can access only their /src mount, never its
            # backing directory, the export target or private side channels.
            work.parent.chmod(0o700)
            receipt = run(client, job, work, initial, session, deadline)
        require(not supervisor.ROOT.exists() and not supervisor.GROUP.exists() and not Path('/deps').exists())
        session.finish(receipt)


def _locations(error):
    # Only the immutable guest modules. No exception text, source lines,
    # arguments or task paths on the public console.
    roots = (Path('/src/benchmarks/r67_r71'), Path('/src/app/runtime'), Path('/r71/clients'),
             Path('/r71/r67_r71'), Path('/r71/goal'))
    cursor, frames = error.__traceback__, []
    while cursor:
        path = Path(cursor.tb_frame.f_code.co_filename)
        if path.parent in roots and path.suffix == '.py' and path.stem.isidentifier():
            frames.append((path, cursor.tb_lineno))
        cursor = cursor.tb_next
    for path, number in frames[-5:]:
        print(f'  File "{path}", line {number}', flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        _locations(exc)
        raise SystemExit('R71 trial stopped') from None
