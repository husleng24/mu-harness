"""Trusted, single-threaded guest launcher for the production one-shot CLI."""
from contextlib import ExitStack
import errno
import fcntl
import json
import os
from pathlib import Path
import pty
import re
import select
import socket
import stat
import subprocess
import termios
import time

import supervisor as owner
from check_execution import Checks, freeze

PROMPT = b'\nType yes to authorize this action only; anything else denies: '
REVIEW = re.compile(rb'\nProposed (bash|apply_edits|write_file) ([^\n]*)\n'
                    rb'request=([0-9]+) model=([0-9]+) action=([0-9]+)\n(\{.*\})\Z', re.S)
ISOLATED = b'(send this isolated check to the trusted supervisor, discard its changes):'


def _unique(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError('ambiguous approval')
    return value


def proposal(raw):
    """The review is delivered on the CLI's private PTY, never the execution channel."""
    match = REVIEW.search(raw)
    if not match or (match[1] == b'bash' and match[2] != ISOLATED):
        raise ValueError('unexpected terminal review')
    return dict(tool=match[1].decode('ascii'), request=int(match[3]), model=int(match[4]),
                action=int(match[5]), args=json.loads(match[6], object_pairs_hook=_unique))


def _terminal():
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    os.setgroups([])
    os.setgid(owner.CLIENT)
    os.setuid(owner.CLIENT)


def _write(fd, data):
    if os.write(fd, data) != len(data):
        raise OSError('incomplete terminal write')


def _private(path):
    st = path.lstat()
    if (path.resolve(strict=True) != path or not stat.S_ISDIR(st.st_mode)
            or st.st_uid != owner.CLIENT or stat.S_IMODE(st.st_mode) != 0o700):
        raise ValueError('private guest directory required')


def launch(binary, workspace, store, task, authorize, *, model, requests, max_tokens, deadline,
           model_channel, timeout_ms=120000, handoff=None, observe=None):
    """Start exactly one Run. Only a trusted guest entry point may select the binary.

    The caller owns exclusive task, Store and approval access until return.
    authorize receives one fresh review and the snapshot digest; only True grants it.
    model_channel supplies a trusted guest transport and a per-frame handler.
    It has no project access. Return raw diagnostics to
    the trusted caller only. An exception ends the Run without any replay.
    """
    owner.require_guest()
    _private(workspace)
    _private(store)
    if (workspace in (store, *store.parents) or store in workspace.parents
            or not 1 <= requests <= 70 or deadline <= time.monotonic()):
        raise ValueError('invalid task boundaries')
    with ExitStack() as stack:
        server, client = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        stack.enter_context(server)
        stack.enter_context(client)
        checks = Checks(workspace, server, timeout_ms)
        endpoint, remote = socket.socketpair()
        stack.enter_context(endpoint)
        stack.enter_context(remote)
        model_env, step = model_channel(remote.fileno())
        master, slave = pty.openpty()
        stack.callback(os.close, master)
        try:
            flags = termios.tcgetattr(slave)
            flags[3] &= ~termios.ECHO
            flags[1] &= ~termios.OPOST
            termios.tcsetattr(slave, termios.TCSANOW, flags)
            args = ['/usr/bin/setpriv', '--nnp', str(binary), 'run', '--provider', 'deepseek',
                    '--model', model, '--reasoning-effort', 'high', '--max-tokens', str(max_tokens),
                    '--steps', str(9*requests), '--requests', str(requests), '--workspace', str(workspace),
                    '--store', str(store), '--allow-read', '--allow-exec', '--allow-write',
                    '--command-timeout-ms', str(timeout_ms), '--check-fd', str(client.fileno())]
            if handoff is not None:
                args += ['--handoff', str(handoff)]
            env = dict(owner.ENV, **model_env)
            proc = subprocess.Popen(args + ['--', task], env=env, cwd='/', preexec_fn=_terminal,
                                    stdin=slave, stderr=slave, stdout=subprocess.PIPE,
                                    pass_fds=(client.fileno(), remote.fileno()))
        finally:
            os.close(slave)
        client.close()
        remote.close()
        try:
            return _drive(proc, master, checks, authorize, observe, endpoint, step, deadline)
        finally:
            server.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            proc.stdout.close()


def _drive(proc, master, checks, authorize, observe, endpoint, step, deadline):
    output = proc.stdout.fileno()
    peer = checks.peer
    watch = [master, output, peer, endpoint]
    diagnostics, answer = bytearray(), bytearray()
    previous, reviewed, cursor = None, 0, 0

    def event(kind, **fields):
        if observe is not None:
            observe(dict(kind=kind, ns=time.monotonic_ns(), **fields))

    def settle():
        nonlocal previous
        if previous is not None:
            if checks.pending is not None:
                raise ValueError('approved check not consumed')
            event('result', request=previous, after_sha256=freeze(checks.root).digest)
            previous = None

    event('start')
    while watch:
        left = deadline-time.monotonic()
        if left <= 0:
            raise TimeoutError('Run expired')
        for fd in select.select(watch, [], [], left)[0]:
            if fd is endpoint:
                settle()
                if not step(endpoint):
                    watch.remove(endpoint)
                continue
            if fd is peer:
                data, _, flags, _ = peer.recvmsg(131072)
                if flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
                    raise ValueError('truncated channel packet')
                if not data:
                    watch.remove(peer)
                    continue
                checks.handle(data)
                settle()
                continue
            try:
                data = os.read(fd, 65536)
            except OSError as exc:
                if fd != master or exc.errno != errno.EIO:
                    raise
                data = b''
            if not data:
                watch.remove(fd)
                continue
            if fd == master:
                diagnostics.extend(data)
                if len(diagnostics) > 8*1024*1024:
                    raise ValueError('diagnostic capacity')
                if not diagnostics.endswith(PROMPT):
                    continue
                settle()
                item = proposal(diagnostics[cursor:-len(PROMPT)])
                cursor = len(diagnostics)
                if item['request'] <= reviewed:
                    raise ValueError('replayed review')
                reviewed = item['request']
                snap = freeze(checks.root)
                allowed = authorize(json.loads(json.dumps(item)), snap.digest) is True
                if time.monotonic() >= deadline or freeze(checks.root) != snap:
                    raise ValueError('stale approval')
                if allowed:
                    if item['tool'] == 'bash':
                        checks.grant(item['args'], snap)
                    previous = reviewed
                event('vote', **item, allowed=allowed, before_sha256=snap.digest)
                _write(master, b'yes\n' if allowed else b'no\n')
            else:
                answer.extend(data)
                if len(answer) > 4*1024*1024:
                    raise ValueError('output capacity')
    rc = proc.wait(timeout=max(0, deadline-time.monotonic()))
    settle()
    return rc, bytes(answer), bytes(diagnostics)
