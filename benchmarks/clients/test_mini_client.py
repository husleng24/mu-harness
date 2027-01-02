"""Offline CLI control. Pass --runtime DIR for an installed mini 3.1.0 directory."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mini_client as mini


class Packaging(unittest.TestCase):
    def test_reject_partial_wheel(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root)/Path(mini.WHEELS.split()[0]).name).write_bytes(b'partial')
            self.assertRaises(ValueError, mini.install, root)

    def test_loopback_only(self):
        for url in ('https://api.deepseek.com', 'http://127.0.0.1:80/v1/chat/completions/x',
                    'http://127.0.0.1:70000/v1/chat/completions'):
            self.assertRaises(ValueError, mini.command, '/tmp/mini', url, 'edit', 512, shell_fd=5)

    def test_fresh_private_home(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder).resolve()
            url = 'http://127.0.0.1:7777/v1/chat/completions'
            env, argv = mini.command(home, url, 'edit', 65536, shell_fd=5)
            self.assertEqual(env['MSWEA_MODEL_RETRY_STOP_AFTER_ATTEMPT'], '1')
            self.assertFalse(any('API_KEY' in name for name in env))
            self.assertIn('mini_gateway.Shell', argv)
            (home/'.env').touch()
            self.assertRaises(ValueError, mini.command, home, url, 'edit', 65536, shell_fd=5)


def control(runtime, *, submission):
    """Exercise mini's native action, follow-up observation and exit without running a project."""
    commands = ['read marker']
    if submission:
        commands.append('echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT')
    packets = []

    class Chat(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            index = len(packets)
            packets.append((self.path, body))
            tool = dict(type='function', id=str(index),
                        function=dict(name='bash', arguments=json.dumps(dict(command=commands[index]))))
            output = json.dumps(dict(choices=[dict(message=dict(role='assistant', content='',
                                                                tool_calls=[tool]))])).encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(output)))
            self.end_headers()
            self.wfile.write(output)

    runtime = Path(runtime).resolve(strict=True)
    checks = unittest.TestCase()
    with tempfile.TemporaryDirectory() as home, HTTPServer(('127.0.0.1', 0), Chat) as server:
        url = f'http://127.0.0.1:{server.server_port}/v1/chat/completions'
        parent, client = socket.socketpair()
        server.timeout = 10
        parent.settimeout(10)
        with parent, client, parent.makefile('rb') as reader:
            env, argv = mini.command(Path(home).resolve(), url, 'Inspect the marker', 65536, len(commands),
                                     shell_fd=client.fileno())
            argv[0] = sys.executable
            argv[3] = argv[3].replace("'/mini'", repr(str(runtime)))
            argv[argv.index('-c', 4)+1] = str(runtime/'minisweagent/config/mini.yaml')
            with subprocess.Popen(argv, cwd=home, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, pass_fds=(client.fileno(),)) as child:
                client.close()
                try:
                    for i, command in enumerate(commands):
                        server.handle_request()
                        row = reader.readline()
                        if not row:
                            raise AssertionError(child.communicate(timeout=3))
                        checks.assertEqual(json.loads(row), dict(tool_call_id=str(i), command=command))
                        result = dict(returncode=0 if i else 1, exception_info='',
                                      output=command.removeprefix('echo ') if i else 'marker-337')
                        parent.sendall(json.dumps(result).encode()+b'\n')
                    output = child.communicate(timeout=10)
                    checks.assertEqual(child.returncode, 0 if submission else 1, output)
                    trajectory = json.loads((Path(home)/'last_mini_run.traj.json').read_bytes())
                    checks.assertEqual(trajectory['info']['exit_status'], 'Submitted' if submission else 'LimitsExceeded')
                finally:
                    if child.poll() is None:
                        child.kill()
    for path, body in packets:
        checks.assertEqual(path, '/v1/chat/completions')
        checks.assertEqual((body['model'], body['reasoning_effort'], body['stream'], body['max_tokens']),
                           ('deepseek-flash', 'high', False, 65536))
        checks.assertEqual([t['function']['name'] for t in body['tools']], ['bash'])
    if submission:
        last = packets[-1][1]['messages'][-1]
        checks.assertEqual((last['role'], last['tool_call_id']), ('tool', '0'))
        checks.assertEqual(json.loads(last['content']), dict(returncode=1, output='marker-337'))


if __name__ == '__main__':
    if sys.argv[1:2] == ['--runtime']:
        control(sys.argv[2], submission=True)
        control(sys.argv[2], submission=False)
        print('mini synthetic CLI controls passed: failed command feedback, submission, step limit')
        del sys.argv[1:3]
    unittest.main()
