"""Own the client and the HTTP driver only inside one dedicated CLI guest."""
from contextlib import contextmanager
import os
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
