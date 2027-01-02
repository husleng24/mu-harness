"""One writable coding task. Only the disposable Linux supervisor runs this file."""
import errno
import fcntl
import http.server
import json
import os
from pathlib import Path
import pty
import re
import resource
import select
import socket
import subprocess
import sys
import tempfile
import termios
import time

sys.path[:0] = ['/src/app/runtime', '/src/benchmarks', '/r71']
import check_delivery
from check_execution import freeze
import check_launch
import supervisor
from r67_r71 import model_wire, trial_console

WORK = supervisor.SLOT / 'workspace'
SCRATCH = supervisor.SLOT / 'scratch'
LIMIT = 1048576
REVIEW = re.compile(rb'\nProposed (write_file|apply_edits|bash|read_job) [^\n]*\n'
                    rb'request=(\d+) model=(\d+) action=(\d+)\n(\{.*\})\Z', re.S)
ENV = dict(supervisor.ENV, HOME='/tmp', TMPDIR='/tmp', LC_ALL='C.UTF-8', PYTHONDONTWRITEBYTECODE='1')


def require(value):
    if not value:
        raise ValueError('incomplete daily run')


def enter():
    (supervisor.CANDIDATE / 'cgroup.procs').write_text('0')
    os.setgroups([])
    os.setgid(supervisor.WORKER)
    os.setuid(supervisor.WORKER)
    # Also bound files not on the worker's tmpfs, e.g. captured process output.
    resource.setrlimit(resource.RLIMIT_FSIZE, (64*LIMIT, 64*LIMIT))


def terminal():
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    enter()


def verify(job):
    # A new VM gets the independent tests only after the solving VM has exited.
    # Candidate code and its build scripts run as an unprivileged, offline worker.
    command = ['/usr/bin/python3', '-IBS', '/check/'+job['check']+'.py']
    if job['check'] in ('a3', 'b2'):
        command.append('/check/test_run.c')
    with tempfile.TemporaryFile() as out:
        proc = subprocess.run(sandbox('--new-session', '--ro-bind', '/check', '/check',
                                      '--remount-ro', '/workspace') + command,
                              env=ENV, cwd='/', preexec_fn=enter, stdin=subprocess.DEVNULL,
                              stdout=out, stderr=subprocess.STDOUT, timeout=900)
        out.seek(0)
        data = out.read(LIMIT+1)
        require(len(data) <= LIMIT)
        return proc.returncode, b'', data, 0


def sandbox(*extra):
    # Unlike --check-fd the candidate survives the command. No host mount,
    # network, control program or acceptance inputs are available to Bash.
    return ['/usr/bin/setpriv', '--nnp', '/usr/bin/bwrap', '--unshare-all',
            '--unshare-user', '--disable-userns', '--assert-userns-disabled',
            '--die-with-parent', '--cap-drop', 'ALL', '--ro-bind', '/usr', '/usr',
            '--ro-bind', '/lib', '/lib', '--ro-bind', '/bin', '/bin',
            '--ro-bind', '/lib64', '/lib64', '--proc', '/proc', '--dev', '/dev',
            '--bind', str(WORK), '/workspace', '--bind', str(SCRATCH), '/tmp',
            '--bind', str(SCRATCH), '/scratch', *extra, '--chdir', '/workspace',
            '--remount-ro', '/', '--']


def memory_options(job):
    if 'memory' in job:
        require('checkpoint' not in job and job['memory'] in ('decision', 'capacity'))
        return ['--memory', job['memory']]
    if not job.get('checkpoint'):
        return []
    return ['--memory', 'checkpoint', '--memory-trigger-groups', '4', '--memory-keep-groups', '2']


def model_limits(job):
    """Budget selection is independent of the policy for retaining history."""
    budget = job.get('budget', 'daily')
    require(budget in ('daily', 'diagnostic'))
    tokens, requests = (8192, 30) if budget == 'diagnostic' else (65536, 70)
    # One decision and up to eight tool calls per dispatch.
    return str(tokens), str(requests), str(requests * 9)


def mu(job, peer, deadline):
    events, approvals = [], []
    tokens, requests, steps = model_limits(job)
    diagnostics, cursor = bytearray(), 0
    master, slave = pty.openpty()
    flags = termios.tcgetattr(slave)
    flags[3] &= ~termios.ECHO
    flags[1] &= ~termios.OPOST
    termios.tcsetattr(slave, termios.TCSANOW, flags)
    server, endpoint = socket.socketpair()
    with os.fdopen(master, 'rb', buffering=0) as tty, server, endpoint, tempfile.TemporaryFile() as out:
        args = sandbox('--ro-bind', '/mu-study', '/mu') + [
            '/mu', 'run', '--provider', 'deepseek', '--model', 'deepseek-flash',
            '--reasoning-effort', 'high', '--max-tokens', tokens, '--requests', requests,
            '--steps', steps, '--workspace', '/workspace', '--allow-read', '--allow-write',
            '--allow-exec', '--allow-search', '--activity', *memory_options(job), '--', job['task']]
        env = dict(ENV, MU_DEEPSEEK_API_KEY='mu-r67-synthetic', MU_R67_MODEL_FD=str(endpoint.fileno()))
        try:
            proc = subprocess.Popen(args, env=env, cwd='/', preexec_fn=terminal,
                                    pass_fds=(endpoint.fileno(),), stdin=slave, stdout=out, stderr=slave)
        finally:
            os.close(slave)
        endpoint.close()
        watch = [server, tty]
        try:
            while watch:
                ready = select.select(watch, [], [], max(0, deadline-time.monotonic()))[0]
                require(ready)
                for fd in ready:
                    if fd is server:
                        if not model_wire.step(server, peer.exchange, events, deadline=deadline):
                            watch.remove(server)
                        continue
                    try:
                        part = os.read(master, 65536)
                    except OSError as exc:
                        if exc.errno != errno.EIO:
                            raise
                        part = b''
                    if not part:
                        watch.remove(tty)
                        continue
                    diagnostics.extend(part)
                    require(len(diagnostics) <= 8*LIMIT)
                    if diagnostics.endswith(check_launch.PROMPT):
                        match = REVIEW.search(diagnostics[cursor:-len(check_launch.PROMPT)])
                        require(match)
                        request = int(match[2])
                        require(not approvals or request > approvals[-1])
                        require(type(json.loads(match[5])) is dict)
                        approvals.append(request)
                        cursor = len(diagnostics)
                        require(os.write(master, b'yes\n') == 4)
            code = proc.wait(timeout=5)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        out.seek(0)
        answer = out.read(LIMIT+1)
        require(len(answer) <= LIMIT)
        return code, answer, bytes(diagnostics), len(approvals)


def main():
    supervisor.require_guest()
    require(Path('/suite').read_bytes() == b'daily\n')
    job = json.loads(Path('/trial').read_bytes())
    deadline = time.monotonic()+1800
    lease = supervisor.Lease()
    with trial_console.open_peer(deadline) as peer:
        try:
            lease.prepare('build')
            initial = freeze(Path('/input'))
            if job.get('patch'):
                require(job['agent'] == 'verify' and initial.digest == job['initial'])
                initial = check_delivery.rebuild(initial, job['patch'].encode(), job['final'])
            initial.install(WORK)
            for name, _, _ in initial.entries:
                os.chown(WORK/name, supervisor.WORKER, supervisor.WORKER)
            require(peer.admit(json.dumps(job).encode()))
            start = time.monotonic()
            if job['agent'] == 'verify':
                code, answer, log, votes = verify(job)
            else:
                run = mu if job['agent'] == 'mu' else native
                code, answer, log, votes = run(job, peer, deadline)
            elapsed = time.monotonic()-start
            require(not supervisor.populated(supervisor.CANDIDATE))
            digest, patch, problem = None, '', None
            try:
                final = freeze(WORK)
                digest = final.digest
                if initial.digest != digest:
                    require(job['agent'] != 'verify')
                    delta = check_delivery._difference(initial, final)
                    check_delivery.rebuild(initial, delta, digest)
                    patch = delta.decode()
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                # A non-exportable tree is a failed delivery, even on CLI success.
                problem = type(exc).__name__ + ': ' + str(exc)[:256]
            receipt = dict(exit=code, seconds=round(elapsed, 3), approvals=votes,
                           initial=initial.digest, final=digest, patch=patch, export_error=problem,
                           answer=answer.decode(errors='replace'), diagnostic=log.decode(errors='replace'))
        finally:
            cleanup = lease.cleanup()
            require(cleanup['ok'])
        # Lease.run is unused. The client exit is recorded separately.
        receipt['cleanup'] = {k: v for k, v in cleanup.items() if k not in ('started', 'exit')}
        peer.finish(json.dumps(receipt, ensure_ascii=False).encode())



def shell(request):
    command = request['command']
    require(type(command) is str and 0 < len(command.encode()) <= 65536)
    timeout = min(120, request.get('timeout', 120))
    require(0 < timeout <= 120)
    with tempfile.TemporaryFile() as out:
        try:
            p = subprocess.run(sandbox('--new-session') + ['/bin/bash', '-o', 'pipefail', '-c', command],
                               env=ENV, cwd='/', preexec_fn=enter, stdin=subprocess.DEVNULL,
                               stdout=out, stderr=subprocess.STDOUT, timeout=timeout)
            code, failure = p.returncode, ''
        except subprocess.TimeoutExpired:
            code, failure = 124, 'Command timeout'
        out.seek(0)
        data = out.read(131073)
        if len(data) > 131072:
            out.seek(-65536, os.SEEK_END)
            data = data[:65536] + b'\n[output truncated]\n' + out.read(65536)
        return dict(returncode=code, output=data.decode(errors='replace'), exception_info=failure)


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        require(self.path == '/v1/chat/completions' and not self.headers.get('Transfer-Encoding'))
        length = int(self.headers['Content-Length'])
        if not 0 < length <= LIMIT:
            self.server.stop = 'Model request outside the 1 MiB frame'
            self.send_error(413, self.server.stop)
            return
        body = self.rfile.read(length)
        require(len(body) == length)
        peer, pi = self.server.peer, self.server.pi
        if peer.models >= 70 or self.server.stop:
            self.server.stop = self.server.stop or 'Request budget exhausted'
            self.send_error(400, self.server.stop)
            return
        try:
            packet = pi.chat(body) if pi else body
        except ValueError:
            self.server.stop = 'Invalid local model request'
            self.send_error(400, self.server.stop)
            return
        _, raw = peer.exchange(peer.models+1, packet)
        if pi:
            pi.emit(self, body, raw)
        else:
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)


class Gateway(http.server.HTTPServer):
    stop = None

    def handle_error(self, *args):
        raise

    def get_request(self):
        sock, who = super().get_request()
        sock.settimeout(120)
        return sock, who


def native(job, peer, deadline):
    # Only the official client can reach the loopback model endpoint.
    # A separate network namespace and a fresh process serve every shell call.
    use_pi = job['agent'] == 'pi'
    if use_pi:
        from clients import daily_pi as client
    else:
        from clients import mini_client as client
    home = Path('/tmp/daily')
    server, endpoint = socket.socketpair()
    with Gateway(('127.0.0.1', 0), Handler) as gateway, server, endpoint, \
            tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as err:
        gateway.peer, gateway.pi = peer, client if use_pi else None
        url = 'http://127.0.0.1:%d/v1/chat/completions' % gateway.server_port
        env, argv = client.command(str(home), url, job['task'], 65536, shell_fd=endpoint.fileno())
        os.chown(home, supervisor.WORKER, supervisor.WORKER)
        mounts = ['--ro-bind', '/clients', '/clients', '--ro-bind', '/daily_pi.mjs', '/daily_pi.mjs'] if use_pi else [
            '--ro-bind', '/mini', '/mini']
        args = sandbox('--share-net', '--new-session', '--bind', str(home), str(home), *mounts)
        proc = subprocess.Popen(args+argv, env=env, cwd='/', preexec_fn=enter, pass_fds=(endpoint.fileno(),),
                                stdin=subprocess.DEVNULL, stdout=output, stderr=err)
        endpoint.close()
        count = 0
        try:
            with server.makefile('rb') as reader:
                server.settimeout(120)
                while proc.poll() is None:
                    require(time.monotonic() < deadline)
                    ready = select.select([gateway, server], [], [], 0.2)[0]
                    if gateway in ready:
                        gateway.handle_request()
                    if server in ready:
                        line = reader.readline(LIMIT+1)
                        if not line:
                            break
                        require(len(line) <= LIMIT and line.endswith(b'\n') and count < 560)
                        result = shell(json.loads(line))
                        count += 1
                        server.sendall(json.dumps(result, ensure_ascii=False).encode()+b'\n')
            code = proc.wait(timeout=15)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        output.seek(0)
        err.seek(0)
        answer, diagnostic = output.read(4*LIMIT+1), err.read(4*LIMIT+1)
        require(max(len(answer), len(diagnostic)) <= 4*LIMIT)
        if gateway.stop:
            code = code or 1
            diagnostic += b'\nGateway: '+gateway.stop.encode()
        return code, answer, diagnostic, count


if __name__ == '__main__':
    main()
