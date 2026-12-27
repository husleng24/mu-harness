"""A single Pi client on an already mounted and checked study disk. No account or host fallback."""
import hashlib
import json
import os
from pathlib import Path
import socket
import tempfile
from types import SimpleNamespace

import cli_frames
import cli_http
import cli_process
import guest
import native_project
import pi_bridge
import pi_files
import pi_session


def command(home, url, task, fd, tokens):
    guest.check(type(task) is bytes and 0 < len(task) <= 16384 and b'\0' not in task
                and type(fd) is int and fd >= 3, 'unexpected Pi arguments')
    guest.check(tokens == 393216 and type(tokens) is int, 'unregistered output limit')
    env, argv, preset, version = guest.command_for('pi', 70, home, url)
    path = home/'models.json'
    settings = json.loads(path.read_bytes())
    model, = settings['providers']['fixture']['models']
    guest.check(model['id'] == guest.MODEL and model['reasoning'] is True, 'different Pi provider')
    model.update(contextWindow=1048576, maxTokens=tokens)
    path.write_text(guest.compact(settings))
    guest.check(argv[-2:] == ['--', guest.PROMPT] and version == '1.12.0', 'unexpected Pi setup')
    argv[-2:] = ['--no-builtin-tools', '--extension', '/pi_extension.mjs', '--', task.decode()]
    env['MU_PI_FD'] = str(fd)
    # The launch report binds the variable task and binary separately.
    recipe = dict(preset=preset, model=model, argv=argv[:-1], version=version, uid=guest.CLIENTS['pi'], cwd='/src')
    return env, argv, hashlib.sha256(guest.compact(recipe).encode()).hexdigest()


# A compact ordered record per vote. The desktop already has the original
# callback and call ID. Keep the whole 70 x 8 case within the 256 KiB report.
FIELDS = ('turn', 'callback_sha256', 'name', 'mode', 'operations', 'error', 'observed_sha256',
          'before_sha256', 'after_sha256', 'status', 'bytes', 'output_sha256')


def terminal(session, count, rc, blocked, limit=70):
    guest.check(session.ready and session.active is None and 0 < session.turn == count <= limit <= 70
                and rc in (0, 1) and (not blocked or (count == limit and rc != 0))
                and (rc != 0 or not session.observed), 'incomplete Pi exit')
    actions = [[record.get(field) for field in FIELDS] for record in session.actions]
    denied = sum(r['mode'] == 'deny' for r in session.actions)
    return dict(counts=[count, len(actions)-denied, denied], returncode=rc, blocked=blocked,
                unobserved=len(session.observed), actions=actions)


def _run(console, project, service, task, env, argv, local, remote, deadline):
    session = pi_session.Pi(console, project)
    bridge = pi_bridge.Bridge(local, session, deadline)
    console.open(task)
    with cli_process.child(argv, guest.CLIENTS['pi'], env, (remote.fileno(),), cwd='/src') as proc:
        remote.close()
        exit_fd = os.pidfd_open(proc.pid)
        try:
            cli_process.pump(exit_fd, service, bridge)
            rc = proc.wait(timeout=5)
        finally:
            os.close(exit_fd)
    guest.check(bridge.installed and bridge.ready, 'unconfirmed Pi extension')
    return session, rc


def trial(task, start, revision, deadline, limit, tokens, driver_env):
    native_project._guest()
    uid = guest.CLIENTS['pi']
    project = SimpleNamespace(run=native_project.run, revision=lambda: revision(start['head']), file=pi_files.file)
    with Path(guest.ENTRY['pi'][-1]).open('rb') as source:
        binary = hashlib.file_digest(source, 'sha256').hexdigest()
    listener, driver = socket.socketpair()
    with listener, driver, tempfile.TemporaryDirectory(prefix='pi-') as location:
        os.chown(location, uid, uid)
        params = ['/usr/bin/setpriv', '--nnp', '/job', 'http', 'pi', str(driver.fileno()), str(deadline), str(limit)]
        with cli_process.child(params, guest.DRIVER, driver_env, (driver.fileno(),)) as process:
            driver.close()
            service = cli_http.Supervisor(listener, deadline)
            url = service.start()
            local, remote = socket.socketpair()
            with local, remote:
                env, argv, config = command(Path(location), url, task, remote.fileno(), tokens)
                print('NATIVE_READY', 'pi', hashlib.sha256(task).hexdigest(), start['head'], start['tree'],
                      binary, limit, tokens, config, flush=True)
                with guest.console() as ports, os.fdopen(os.dup(ports[0]), 'rb') as reader, \
                        os.fdopen(os.dup(ports[0]), 'wb') as writer:
                    console = cli_frames.Console(reader, writer)
                    session, rc = _run(console, project, service, task, env, argv, local, remote, deadline)
            blocked = service.close()
            guest.check(process.wait(timeout=5) == 0, 'failed HTTP driver')
            service.stream.remaining()
    return terminal(session, service.count, rc, blocked, limit)
