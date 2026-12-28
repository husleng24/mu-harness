#!/usr/bin/python3 -IB
"""One authorized public diagnostic on a fresh, credential-free KVM work disk."""
import base64
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guest
import joint_project as project
import native_channel
import native_frames
import native_project
import native_shell
import workspace_view

ENV = dict(PATH='/usr/bin:/bin', LC_ALL='C.UTF-8', HOME='/nonexistent')
REQUESTS, TOKENS = 70, 393216
SECONDS = 10800
READ = {b'read_file', b'find_paths', b'search_text', b'read_evidence', b'read_job'}
WRITE = {b'write_file', b'apply_edits'}


def check(ok):
    if not ok:
        raise ValueError('diagnostic guest stopped')


def registered():
    path = Path('/study-task')
    info = path.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and stat.S_IMODE(info.st_mode) == 0o444
          and 0 < info.st_size <= 16390)
    name, task = path.read_bytes().split(b'\n', 1)
    check(0 < len(task) <= 16384 and b'\0' not in task)
    if Path('/cli-study').exists():
        check(name in (b'pi', b'codex') and Path('/cli-study').read_bytes() == name+b'\n')
    else:
        check(name in (b'mu-a', b'mu-b'))
    return name.decode('ascii'), task


def driver(task, fd, port):
    """The unprivileged driver owns the exchange. Only its parent can start the isolated command."""
    guest.identity(guest.DRIVER)
    with socket.socket(fileno=fd) as local, os.fdopen(port, 'rb') as reader, os.fdopen(os.dup(port), 'wb') as writer:
        console = native_frames.Console(reader, writer)

        def vote(seq, request, model, action, name, args, allowed):
            check(allowed == (console.mode != b'deny'))
            packet = b'%d %s %d ' % (request, console.mode, len(name))+name+args
            check(local.send(packet) == len(packet))
            return local.recv(2) == b'1'

        def turn(frame):
            # Never submit the next model request or ask for another vote
            # while execution or its post-action measurement is unresolved.
            check(local.send(b'ready') == 5 and local.recv(2) == b'1')
            return console.turn(frame)

        counts = native_channel.serve(sys.stdin.buffer, sys.stdout.buffer, turn,
                                      requests=REQUESTS, max_tokens=TOKENS, task=task, on_vote=vote)
        check(console.count == 1+sum(counts))
        print(guest.compact(counts), file=sys.stderr)


def decision(packet, last):
    rid, mode, size, body = packet.split(b' ', 3)
    check(rid.isdigit() and size.isdigit() and last < int(rid) <= REQUESTS*9
          and 0 < int(size) < len(body) <= 65536)
    name, arguments = body[:int(size)], body[int(size):]
    if last == -1:
        check(int(rid) == 0 and name == b'open' and mode in (b'open', b'deny'))
    elif mode != b'deny':
        if name == b'bash':
            check(mode in (b'execute', b'git') and native_shell.supported(arguments))
        else:
            check(mode == b'approve' and name in READ | WRITE)
    return int(rid), mode, name, arguments


def clean_start(start):
    """Check the actual project under the isolated project UID before opening the client."""
    expected = (start['head']+'\n'+start['tree']+'\n').encode()
    status, raw = native_project.run('git rev-parse --verify HEAD && git rev-parse --verify "HEAD^{tree}"'
                                     ' && git status --porcelain --untracked-files=all', 30000)
    check(status == 0 and raw == expected and not project.GROUP.exists())


def revision(base):
    """Fingerprint the visible patch and nonignored untracked files, not Git timestamps or HEAD.

    Only the pinned project tools read these files. An unreadable, unsupported
    or oversized input stops collection. No checkout, staging or index writes.
    """
    check(re.fullmatch('[0-9a-f]{40}', base))
    command = r'''set -eu
{
    git diff --no-ext-diff --no-textconv --no-renames --binary @BASE@ -- | sha256sum
    git ls-files -z --others --exclude-standard | while IFS= read -r -d '' entry; do
        printf '%s\0' "$entry"
        if test -L "$entry"; then
            printf 'link\0'
            readlink -- "$entry"
        else
            test -f "$entry"
            stat -c '%a' -- "$entry"
            sha256sum <"$entry"
        fi
    done
} | sha256sum
'''.replace('@BASE@', base)
    status, raw = native_project.run(command, 30000)
    check(status == 0 and re.fullmatch(rb'[0-9a-f]{64}  -\n', raw))
    return raw[:64].decode()


def supervise(local, uid, client, base, deadline):
    last = -1
    changes, commands = {}, {}
    before = None
    while True:
        left = (deadline-time.monotonic_ns())/1e9
        check(left > 0)
        local.settimeout(left)
        packet = local.recv(65700)
        if before is not None:
            changes[str(last)] = dict(before_sha256=before, after_sha256=revision(base))
            before = None
        if not packet:
            check(last >= 0 and not project.GROUP.exists() and not os.path.lexists(native_shell.SOCKET))
            return changes, commands
        if packet == b'ready':
            check(time.monotonic_ns() < deadline and not project.GROUP.exists()
                  and not os.path.lexists(native_shell.SOCKET) and local.send(b'1') == 1)
            continue
        check(len(packet) < 65700)
        last, mode, name, args = decision(packet, last)
        if mode in (b'execute', b'git') or (name in WRITE and mode == b'approve'):
            before = revision(base)
        check(time.monotonic_ns() < deadline and not project.GROUP.exists())
        if name == b'bash':
            with native_shell.Approval(uid, client.pid, args, mode != b'deny', deadline) as grant:
                check(local.send(b'1') == 1)
                if mode != b'deny':
                    status, size = grant.dispatch(partial(native_project.run, delivery=mode == b'git'))
                    commands[str(last)] = dict(mode=mode.decode(), status=status, bytes=size)
        else:
            check(local.send(b'1') == 1)


def trial(name, task):
    uid = guest.CLIENTS[name]
    root = Path('/src')
    check(root == Path.cwd() and os.path.samefile(root, '/mnt/app')
          and root.stat().st_uid == root.stat().st_gid == uid
          and os.statvfs(root/'.git').f_flag & os.ST_RDONLY and not os.statvfs(root).f_flag & os.ST_RDONLY)
    start = project._identity(project._baseline())
    clean_start(start)
    if name in guest.ENTRY:
        import cli_process
        deadline = time.monotonic_ns()+SECONDS*10**9
        terminal = cli_process.trial(name, task, start, revision, deadline, REQUESTS, TOKENS, ENV)
        check(time.monotonic_ns() < deadline and not project.GROUP.exists())
        print('NATIVE_END', base64.b64encode(guest.compact(terminal).encode()).decode(), flush=True)
        return
    binary = Path('/tmp/build-'+name+'/attempt')
    with binary.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    prefix = ['/usr/bin/setpriv', '--nnp']
    command = prefix + [str(binary), str(REQUESTS), guest.MODEL, task.decode(), str(TOKENS)]
    print('NATIVE_READY', name, hashlib.sha256(task).hexdigest(), start['head'], start['tree'],
          digest, REQUESTS, TOKENS, flush=True)
    receive, send = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    deadline = time.monotonic_ns()+SECONDS*10**9
    with receive, send, tempfile.TemporaryFile() as output, guest.console() as ports:
        check(len(ports) == 1)
        fds = (send.fileno(), *ports)
        service = prefix + ['/job', 'driver', *map(str, fds)]
        with subprocess.Popen(service, **guest.role(guest.DRIVER, ENV), pass_fds=fds,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd='/') as peer:
            send.close()
            try:
                with subprocess.Popen(command, **guest.role(uid, ENV), stdin=peer.stdout,
                                      stdout=peer.stdin, stderr=output) as client:
                    # No duplicate writers after spawning. The driver observes
                    # EOF only when the actual client closes its pipe.
                    peer.stdin.close()
                    peer.stdout.close()
                    try:
                        changes, commands = supervise(receive, uid, client, start['head'], deadline)
                        rc = client.wait(timeout=5)
                    finally:
                        if client.poll() is None:
                            os.killpg(client.pid, signal.SIGKILL)
                            client.wait()
                check(peer.wait(timeout=5) == 0 and rc in (0, 1, 3) and 0 < output.tell() <= 32768)
                counts = json.loads(peer.stderr.read(128))
                output.seek(0)
                terminal = dict(returncode=rc, counts=counts, changes=changes, commands=commands,
                                stderr=base64.b64encode(output.read()).decode())
            finally:
                if peer.poll() is None:
                    peer.kill()
    check(time.monotonic_ns() < deadline)
    print('NATIVE_END', base64.b64encode(guest.compact(terminal).encode()).decode(), flush=True)


def main(args):
    guest.MU_TARGET = 'attempt'
    name, task = registered()
    if not args:
        return guest.main(after_build=lambda: subprocess.run(['/joint-setup'], cwd='/',
                                                            stdin=subprocess.DEVNULL).returncode)
    if name in guest.ENTRY and args[0] == 'http':
        import cli_http
        check(len(args) == 5 and args[1] == name and int(args[4]) == REQUESTS)
        return cli_http.serve(name, *map(int, args[2:]))
    if name in guest.ENTRY and args[0] == 'launch':
        guest.identity(guest.CLIENTS[name])
        check(args[1] == name and args[2:2+len(guest.ENTRY[name])] == guest.ENTRY[name] and args[-2:] == ['--', task.decode()]
              and Path.cwd() == Path('/src') and Path.cwd().stat().st_uid == os.getuid()
              and not os.access(guest.PRIVATE, os.R_OK) and os.statvfs('.git').f_flag & os.ST_RDONLY)
        if name == 'codex':
            check(os.statvfs('.').f_flag & os.ST_RDONLY)
        os.execv(args[2], args[2:])
    if name in ('mu-a', 'mu-b') and len(args) == 3 and args[0] == 'driver':
        return driver(task, int(args[1]), int(args[2]))
    project._guest()
    op, requested, tag = args
    check(name == requested and tag == 'study')
    if op in ('view-client', 'view-collector'):
        workspace_view.attach(name+'-study', collector=op == 'view-collector')
        if op == 'view-client':
            print('MAPPED_VIEW', flush=True)
        return
    if op == 'trial':
        return trial(name, task)
    check(os.statvfs('/work').f_flag & os.ST_RDONLY)
    if op == 'frozen':
        check(not project.GROUP.exists() and not os.path.lexists(native_shell.SOCKET)
              and not os.path.lexists('/run/codex-study.sock'))
        return
    check(op == 'collect')
    body, bundle = workspace_view.collect(8*1024*1024)
    print('NATIVE_COLLECTION', base64.b64encode(body).decode(), flush=True)
    for offset in range(0, len(bundle), 49152):
        print('NATIVE_PART', offset//49152, base64.b64encode(bundle[offset:offset+49152]).decode(), flush=True)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
