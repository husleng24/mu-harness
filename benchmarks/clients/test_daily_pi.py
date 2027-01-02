"""Offline Pi checks. Pass --pi PATH for the pinned CLI with a synthetic loopback responder."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import select
import shutil
import socket
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import daily_pi, guest
from goal.test_cli_request import pi, wire


class DailyPi(unittest.TestCase):
    def test_native_request(self):
        packet = pi()
        message = json.loads(daily_pi.chat(wire(packet), 4096))
        self.assertEqual(message['messages'], packet['messages'])
        self.assertEqual(message['tools'], packet['tools'])
        self.assertFalse(message['stream'])
        self.assertEqual(message['max_tokens'], 4096)
        for change in [dict(model='other'), dict(reasoning_effort='low'),
                       dict(tools=packet['tools'][1:]), dict(max_completion_tokens=1)]:
            with self.assertRaises(ValueError):
                daily_pi.chat(wire(packet | change), 4096)

    def test_fresh_configuration(self):
        with TemporaryDirectory() as folder:
            home = Path(folder).resolve()
            url = 'http://127.0.0.1:10001/v1/chat/completions'
            for bad in [url.replace('127.0.0.1', 'example.org'), url.replace('10001', '70000')]:
                with self.assertRaises(ValueError):
                    daily_pi.command(home, bad, 'task', 65536, shell_fd=3)
            env, argv = daily_pi.command(home, url, 'task', 65536, shell_fd=3)
            self.assertEqual(argv[-2:], ['--', 'task'])
            self.assertIn('--no-builtin-tools', argv)
            self.assertIn(argv[-3], daily_pi.assets())
            self.assertEqual(env['MU_PI_FD'], '3')
            with self.assertRaises(ValueError):
                daily_pi.command(home, url, 'task', 65536, shell_fd=3)


def offline(exe):
    """Exercise real Pi file operations, framing, and feedback without running a shell."""
    calls = [('write', dict(path='src/value', content='user\npending\n')),
             ('edit', dict(path='src/value', oldText='pending', newText='correct')),
             ('read', dict(path='src/value')),
             ('read', dict(path='../private')),
             ('write', dict(path='link', content='changed')),
             ('bash', dict(command='synthetic-check', timeout=3))]
    reports = []

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            assert self.path == '/v1/chat/completions'
            body = self.rfile.read(int(self.headers['Content-Length']))
            message = json.loads(daily_pi.chat(body))
            n = len(reports)
            last = message['messages'][-1]
            if n:
                assert last['tool_call_id'] == 'id'+str(n-1)
                assert message['messages'][-2]['reasoning_content'] == 'synthetic marker'
            reports.append(last['content'])
            reply = json.loads(guest.chat_reply('bash' if n < len(calls) else None, 'pi'))
            if n < len(calls):
                name, args = calls[n]
                reply['choices'][0]['message']['reasoning_content'] = 'synthetic marker'
                call, = reply['choices'][0]['message']['tool_calls']
                call.update(id='id'+str(n), function=dict(name=name, arguments=guest.compact(args)))
            daily_pi.emit(self, body, wire(reply))

    with TemporaryDirectory() as folder, HTTPServer(('127.0.0.1', 0), Fixture) as server:
        root = Path(folder).resolve()
        work = root/'work'
        work.mkdir()
        private = root/'private'
        private.write_text('outside')
        (work/'link').symlink_to(private)
        url = 'http://127.0.0.1:%d/v1/chat/completions' % server.server_port
        local, remote = socket.socketpair()
        with local, remote:
            env, cmd = daily_pi.command(root/'client', url, 'offline fixture', 65536, shell_fd=remote.fileno())
            env['PATH'] = str(Path(shutil.which('node')).parent)+':/usr/bin:/bin'
            cmd[:2] = [str(exe)]
            cmd[-3] = str(Path(daily_pi.__file__).with_suffix('.mjs'))
            with subprocess.Popen(cmd, env=env, cwd=work, pass_fds=(remote.fileno(),),
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as proc:
                remote.close()
                try:
                    while len(reports) <= len(calls):
                        ready = select.select([server, local], [], [], 15)[0]
                        assert ready
                        if server in ready:
                            server.handle_request()
                        if local in ready:
                            with local.makefile('rb') as stream:
                                request = json.loads(stream.readline(1024))
                            assert request == dict(tool_call_id='id5', **calls[-1][1])
                            local.sendall(wire(dict(output='checked', returncode=3, exception_info=''))+b'\n')
                    output, _ = proc.communicate(timeout=10)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                assert not proc.returncode and b'control-complete' in output
        assert private.read_text() == 'outside' and (work/'src/value').read_text() == 'user\ncorrect\n'
        assert 'correct' in reports[3] and 'workspace' in reports[4] and 'workspace' in reports[5]
        assert 'checked' in reports[6] and 'code 3' in reports[6]
        print('Pi offline CLI verified', len(reports), 'requests')


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--pi':
        offline(Path(sys.argv[2]).resolve())
    else:
        unittest.main()
