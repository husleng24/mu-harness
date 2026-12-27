"""Own the client and the HTTP driver only inside one dedicated CLI guest."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import tempfile
import select
import signal
import socket
import subprocess

if __package__:
    from . import guest, native_project
else:
    import guest
    import native_project


@contextmanager
def child(argv, uid, env, fds, *, cwd='/'):
    """Start a single guest process group. The caller checks its exit status before leaving."""
    native_project._guest()
    guest.check(uid in (guest.DRIVER, guest.CLIENTS['pi'], guest.CLIENTS['codex'])
                and argv[:2] == ['/usr/bin/setpriv', '--nnp'], 'unexpected CLI role')
    with subprocess.Popen(argv, **guest.role(uid, env), cwd=cwd, pass_fds=fds,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
        try:
            yield proc
            guest.check(proc.returncode is not None, 'CLI exit not checked')
        finally:
            # The direct child may already have exited while descendants still own a descriptor.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            else:
                proc.wait(timeout=5)
                raise ValueError('unfinished CLI process group')


def pump(exit_fd, http, bridge):
    """Serialize callbacks and model requests until the client closes both channels.

    exit_fd is the guest client's pidfd. Pi waits for each reply, so two
    outstanding requests, an incomplete frame or an early exit are errors.
    """
    peer, callback = http.stream.peer, bridge.stream.peer

    def closed():
        return callback.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT) == b''

    while True:
        readable, _, _ = select.select([exit_fd, peer, callback], [], [], http.stream.remaining())
        if not readable:
            raise TimeoutError('CLI trial deadline')
        if exit_fd in readable:
            guest.check(peer not in readable and callback in readable and closed(), 'unexpected CLI exit')
            return
        guest.check(len(readable) == 1, 'simultaneous CLI requests')
        if peer in readable:
            http.handle(bridge)
        elif closed():
            # A closing descriptor can become readable just before process exit.
            ready, _, _ = select.select([exit_fd, peer], [], [], min(5, http.stream.remaining()))
            guest.check(ready == [exit_fd], 'client lost its callback')
            return
        else:
            bridge.handle()


def trial(name, task, start, revision, deadline, limit, tokens, driver_env):
    """One guest-only transport and collection lifecycle, with separate native client operations."""
    import cli_frames
    import cli_http

    native_project._guest()
    if name == 'pi':
        import pi_job as client
    else:
        guest.check(name == 'codex', 'unknown CLI')
        import codex_job as client

    uid = guest.CLIENTS[name]
    with Path(guest.ENTRY[name][-1]).open('rb') as source:
        binary = hashlib.file_digest(source, 'sha256').hexdigest()
    listener, driver = socket.socketpair()
    with listener, driver, tempfile.TemporaryDirectory(prefix=name+'-') as location:
        os.chown(location, uid, uid)
        params = ['/usr/bin/setpriv', '--nnp', '/job', 'http', name, str(driver.fileno()), str(deadline), str(limit)]
        with child(params, guest.DRIVER, driver_env, (driver.fileno(),)) as process:
            driver.close()
            service = cli_http.Supervisor(listener, deadline)
            url = service.start()
            with client.setup(Path(location), url, task, lambda: revision(start['head']), deadline, tokens) as context:
                env, argv, config, fds, run = context
                print('NATIVE_READY', name, hashlib.sha256(task).hexdigest(), start['head'], start['tree'],
                      binary, limit, tokens, config, flush=True)
                with guest.console() as ports, os.fdopen(os.dup(ports[0]), 'rb') as reader, \
                        os.fdopen(os.dup(ports[0]), 'wb') as writer:
                    console = cli_frames.Console(reader, writer)
                    console.open(task)
                    with child(argv, uid, env, fds, cwd='/src') as proc:
                        exit_fd = os.pidfd_open(proc.pid)
                        try:
                            session = run(console, service, proc, exit_fd)
                            rc = proc.wait(timeout=5)
                        finally:
                            os.close(exit_fd)
            blocked = service.close()
            guest.check(process.wait(timeout=5) == 0, 'failed HTTP driver')
            service.stream.remaining()
    return client.terminal(session, service.count, rc, blocked, limit)
