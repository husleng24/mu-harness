"""Run exactly one pinned Pi or Codex CLI on an exclusively owned disposable R71 copy."""
from contextlib import contextmanager, ExitStack
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time

ADAPTER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADAPTER/'clients'))
import cli_http
import cli_paths
import cli_process
import cli_stream
import guest

if __name__ == '__main__':
    sys.path.insert(0, str(ADAPTER))
from r67_r71.native_view import View, check, hooks, require_guest

DRIVER = 1002
PYTHON = ['/usr/bin/setpriv', '--nnp', '/usr/bin/python3', '-IBS', str(Path(__file__).resolve())]
ENV = {'PATH': '/usr/bin:/bin', 'HOME': '/nonexistent', 'LC_ALL': 'C.UTF-8'}


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _binary(path):
    with Path(path).open('rb') as src:
        return hashlib.file_digest(src, 'sha256').hexdigest()


def _role(uid):
    guest.identity(uid)
    check(sys.platform == 'linux' and sys.flags.isolated and ADAPTER == Path('/r71')
          and Path('/privileged').is_file() and Path('/suite').read_bytes() == b'r71\n'
          and b'rdinit=/init' in Path('/proc/cmdline').read_bytes().split()
          and Path('/proc/self/cgroup').read_bytes() == b'0::/suite\n'
          and socket.if_nameindex() == [(1, 'lo')])


def _http(name, fd, deadline_ns, limit):
    # A different uid from both the official client and the check worker.
    _role(DRIVER)
    with socket.socket(fileno=fd) as peer, cli_http._Server(('127.0.0.1', 0), cli_http.Handler) as server:
        stream = cli_stream.Stream(peer, deadline_ns)
        server.control = control = cli_http.Control(name, stream, limit)
        server.channel = ()
        stream.send(str(server.server_port).encode())
        while True:
            readable, _, _ = select.select([peer, server], [], [], stream.remaining())
            if readable == [peer]:
                check(peer.recv(1) == b'' and not control.failure and control.count)
                stream.send(guest.compact(dict(count=control.count, blocked=control.blocked)).encode())
                return
            check(readable == [server] and not control.blocked)
            before = control.count
            server.handle_request()
            check(not control.failure and (control.blocked or control.count == before+1))


def _launch(name, digest, *command):
    _role(guest.CLIENTS[name])
    check(list(command[:len(guest.ENTRY[name])]) == guest.ENTRY[name]
          and command[-2] == '--' and _sha(command[-1].encode()) == digest
          and Path.cwd() == Path('/src') and Path.cwd().stat().st_uid == os.getuid()
          and not os.access(guest.PRIVATE, os.R_OK) and not Path('.git').exists()
          and os.statvfs('.').f_flag & os.ST_RDONLY)
    if name == 'codex':
        check(os.path.samefile('/bin/bash', '/proof-shell'))
    os.execv(command[0], command)


def _file(fd):
    import pi_files
    _role(guest.CLIENTS['pi'])
    info = os.fstat(fd)
    check(stat.S_ISDIR(info.st_mode) and info.st_uid == info.st_gid == os.getuid()
          and stat.S_IMODE(info.st_mode) == 0o700 and os.path.samestat(info, os.stat('/src')))
    data = sys.stdin.buffer.read(guest.STREAM_BYTES+1)
    check(len(data) <= guest.STREAM_BYTES)
    print(guest.compact(pi_files._operate(fd, *json.loads(data))))


def _literal(work, op, path, content, timeout):
    require_guest()
    data = guest.compact([op, path, content]).encode()
    check(len(data) <= guest.STREAM_BYTES)
    fd = os.open(work, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        result = subprocess.run(PYTHON + ['file', str(fd)], **guest.role(guest.CLIENTS['pi'], ENV), cwd='/',
                                input=data, pass_fds=(fd,), capture_output=True, check=True, timeout=timeout)
    finally:
        os.close(fd)
    check(not result.stderr and 0 < len(result.stdout) <= guest.STREAM_BYTES)
    return json.loads(result.stdout)


def _changes(before, after, targets):
    # Accept only additions/updates and newly needed parent directories.
    check(before.identity == after.identity and targets)
    old = {name: (mode, data) for name, mode, data in before.entries}
    new = {name: (mode, data) for name, mode, data in after.entries}
    check(old.keys() <= new.keys())
    for name, (mode, data) in new.items():
        if old.get(name) != (mode, data):
            if data is None:
                check(name not in old and any(t.startswith(name+'/') for t in targets))
            else:
                check(name in targets and mode == old.get(name, (0o644, None))[0])


class Project:
    """Bind each client callback to a quiescent revision and the common foreground lease.

    Pi and Codex sessions already correlate callbacks to the matching vote
    and enforce single use. An exception tears down the complete client.
    """
    def __init__(self, view, console, deadline, timeout_ms):
        import check_execution
        self.checks = check_execution
        self.view, self.work, self.console = view, view.work, console
        self.timeout, self.deadline = timeout_ms, deadline
        self.snapshot = self.checks.freeze(self.work)
        self.patch = None
        self.commands, self.pending = ExitStack(), set()

    def _left(self):
        left = self.deadline-time.monotonic()
        if left <= 0:
            raise TimeoutError('native client deadline')
        return left

    def revision(self):
        self._left()
        check(self.patch is None and self.checks.freeze(self.work) == self.snapshot)
        return self.snapshot.digest

    def vote(self, raw):
        digest = self.revision()
        answer = self.console.vote(raw, digest)
        check(answer in (b'deny', b'read', b'write', b'execute') and digest == self.revision())
        return answer

    def post(self, body, observations):
        check(not self.pending)
        self.revision()
        reply = self.console.post(body, observations)
        self.revision()
        return reply

    def expect(self, script, reads):
        # This callback runs only after Codex's approved PreToolUse. A
        # concurrent command can share this same, still sealed revision.
        check(self.view.client == 'codex' and script not in self.pending)
        self.revision()
        if not self.pending:
            self.commands.enter_context(self.view.command_view(self.snapshot))
        self.pending.add(script)
        reads.expect(script)

    def run(self, command, timeout, *, delivery):
        check(delivery is False and type(timeout) is int and 0 < timeout <= 120000)
        if self.view.client == 'codex':
            check(command in self.pending)
            self.pending.remove(command)
            if not self.pending:
                self.commands.close()
        self.revision()
        end = min(self.deadline, time.monotonic()+min(timeout, self.timeout)/1000)
        with self.view.check_namespace(), self.checks.isolated(self.snapshot, '.', command, end, None) as result:
            code, out, err = result
        self.revision()
        return code, out+err

    def _update(self, targets):
        after = self.checks.freeze(self.work)
        _changes(self.snapshot, after, targets)
        self.snapshot = after

    def file(self, op, path, content):
        check(self.view.client == 'pi' and cli_paths.literal(path))
        self.revision()
        result = _literal(self.work, op, path, content, min(30, self._left()))
        if op in ('mkdir', 'writeFile') and 'error' not in result:
            self._update([path])
        self.revision()
        return result

    def begin_patch(self, command):
        import codex_patch
        check(not self.pending)
        self.revision()
        targets = cli_paths.targets(command)
        check(self.view.client == 'codex' and targets)
        codex_patch.check_files(self.work, targets)
        self.patch = targets
        self.view.seal(False)

    def finish_patch(self):
        check(self.patch)
        self.view.seal(True)
        self._update(self.patch)
        self.patch = None
        self.revision()


@contextmanager
def _child(argv, uid, env, fds=(), cwd='/'):
    require_guest()
    check(uid in (1002, 1003, 1004) and argv[:len(PYTHON)] == PYTHON)
    with subprocess.Popen(argv, **guest.role(uid, env), cwd=cwd, pass_fds=fds,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
        try:
            yield proc
            check(proc.returncode is not None)
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            else:
                proc.wait(timeout=5)
                if sys.exc_info()[0] is None:
                    raise ValueError('unclosed native client process group')


def _command(name, home, url, task, fd, tokens):
    if name == 'pi':
        import pi_job
        env, cmd, config = pi_job.command(home, url, task, fd, 393216)
        settings = home/'models.json'
        data = json.loads(settings.read_bytes())
        model, = data['providers']['fixture']['models']
        model['maxTokens'] = tokens
        settings.write_text(guest.compact(data))
    else:
        import codex_job
        hooks_file = Path('/etc/codex/hooks.json')
        info = hooks_file.lstat()
        check(info.st_uid == 0 and info.st_mode == 0o100444 and info.st_size <= 1024)
        env, cmd, config = codex_job.command(home, url, task, hooks_file.read_bytes())
        settings = home/'config.toml'
        # Select the official client's model catalog before startup. Leave
        # tool registration, command generation and hook dispatch to Codex.
        preset = settings.read_text()
        check(preset.startswith('model = "deepseek-flash"\n') and 'model_catalog_json' not in preset)
        settings.write_text('model_catalog_json = "/r71/catalog.json"\n'+preset)
    check(cmd[:5] == ['/usr/bin/setpriv', '--nnp', '/job', 'launch', name])
    settings.chmod(0o444)
    effective = dict(recipe=config, max_tokens=tokens, entry=name,
                     settings_sha256=_sha(settings.read_text().replace(url, 'http://127.0.0.1:PORT').encode()))
    return env, PYTHON+['launch', name, _sha(task), *cmd[5:]], effective


def _trial(name, project, task, home, url, service, deadline, admit, pin):
    console = project.console
    uid = guest.CLIENTS[name]
    with ExitStack() as stack:
        if name == 'pi':
            import pi_job as job
            import pi_bridge
            import pi_session
            local, remote = socket.socketpair()
            stack.enter_context(local)
            stack.enter_context(remote)
            fds = (remote.fileno(),)
            session = pi_session.Pi(project, project)
        else:
            import codex_job as job
            import codex_bridge
            import codex_session
            listener, reads = stack.enter_context(hooks())
            stack.enter_context(project.commands)
            fds = ()
            session = codex_session.Codex(project, project, lambda script: project.expect(script, reads))
        env, argv, config = _command(name, home, url, task, fds[0] if fds else None, console.max_tokens)
        config.update(timeout_ms=project.timeout, adapter_sha256=pin['adapter_sha256'])
        version = dict(pin, binary_sha256=_binary(guest.ENTRY[name][-1]),
                       config_sha256=_sha(guest.compact(config).encode()))
        if name == 'pi':
            version['node_sha256'] = _binary(guest.ENTRY[name][0])
        launch = dict(version=version, initial_sha256=project.revision(), task_sha256=_sha(task),
                      requests=console.requests, max_tokens=console.max_tokens, timeout_ms=project.timeout)
        check(admit(launch) is True)
        project.revision()
        with _child(argv, uid, env, fds, cwd='/src') as proc:
            exit_fd = os.pidfd_open(proc.pid)
            try:
                if name == 'pi':
                    remote.close()
                    bridge = pi_bridge.Bridge(local, session, deadline)
                    cli_process.pump(exit_fd, service, bridge)
                    check(bridge.installed and bridge.ready)
                else:
                    codex_bridge.pump(exit_fd, service, listener, session, proc.pid, reads)
                rc = proc.wait(timeout=5)
            finally:
                os.close(exit_fd)
        report = job.terminal(session, service.count, rc, service.close(), console.requests)
        console.finish(session, report)
        report.update(launch=launch, fields=list(job.FIELDS), final_sha256=project.revision())
        return report


def run(client, work, task, console, deadline, *, admit, timeout_ms=120000):
    """One privileged disposable Linux guest only. Never runs a client on the host.

    Supply a clean, exclusive copy below a root-only directory outside /src.
    The caller owns teardown and explicit delivery after return. Errors are
    terminal, including unconfirmed closure or partial approvals. deadline
    is an absolute monotonic time in seconds. No automatic export.
    """
    require_guest()
    check(ADAPTER == Path('/r71') and client in guest.ENTRY and console.client == client and console.task == task
          and type(timeout_ms) is int and 1 <= timeout_ms <= 120000 and 0 < deadline-time.monotonic() <= 10800)
    import check_execution
    pin = json.loads((ADAPTER/'identity.json').read_bytes())
    check(pin['entry'] == client and pin['release'] == {'pi': '1.12.0', 'codex': '0.180.0'}[client])
    uid = guest.CLIENTS[client]
    initial = check_execution.freeze(work)
    check(not work.is_relative_to('/src') and work.parent.lstat().st_uid == 0
          and stat.S_IMODE(work.parent.lstat().st_mode) == 0o700)
    for path, mode, _ in initial.entries:
        (work/path).chmod(mode)
        os.chown(work/path, uid, uid)
    work.chmod(0o700)
    os.chown(work, uid, uid)
    view = View(work, client)
    project = Project(view, console, deadline, timeout_ms)
    check(initial.digest == project.revision())
    end = int(deadline*1e9)
    local, remote = socket.socketpair()
    with local, remote, tempfile.TemporaryDirectory(prefix=client+'-') as folder:
        os.chown(folder, uid, uid)
        args = PYTHON+['http', client, str(remote.fileno()), str(end), str(console.requests)]
        with _child(args, DRIVER, ENV, (remote.fileno(),)) as driver:
            remote.close()
            service = cli_http.Supervisor(local, end)
            url = service.start()
            with view.installed():
                report = _trial(client, project, task, Path(folder), url, service, end, admit, pin)
            check(driver.wait(timeout=5) == 0)
            service.stream.remaining()
    check(project.revision() == report['final_sha256'])
    return report


if __name__ == '__main__':
    mode, *params = sys.argv[1:]
    if mode == 'launch':
        _launch(*params)
    elif mode == 'http':
        _http(params[0], *map(int, params[1:]))
    else:
        check(mode == 'file' and len(params) == 1)
        _file(int(params[0]))
