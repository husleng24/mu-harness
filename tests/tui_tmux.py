#!/usr/bin/env python3
"""Optional real tmux integration, offline; not a substitute for human testing.

Run explicitly: python3 tests/tui_tmux.py /absolute/path/to/mu [evidence.json]
Requires an already installed tmux; never installs dependencies or loads user config.
"""
import json
import hashlib
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time


def main():
    if not __debug__:
        raise SystemExit('tmux checks require Python assertions; disable -O and PYTHONOPTIMIZE')
    tmux = shutil.which('tmux')
    if tmux is None:
        raise SystemExit('tmux is not installed; integration was not tested')
    binary = str(Path(sys.argv[1]).resolve(strict=True))
    evidence = {'version': subprocess.check_output([tmux, '-V'], text=True).strip(),
                'platform': [os.uname().sysname, os.uname().release, os.uname().machine],
                'tmux_sha256': hashlib.sha256(Path(tmux).read_bytes()).hexdigest(),
                'binary_sha256': hashlib.sha256(Path(binary).read_bytes()).hexdigest(),
                'exit_status': None, 'reaped': None, 'screens': {}}
    with tempfile.TemporaryDirectory(prefix='mu-tmux-') as root:
        workspace = Path(root)
        (workspace / 'alpha').write_text('TMUX_REAL_FACT')
        env = {'PATH': '/usr/bin:/bin', 'HOME': root, 'LANG': 'C.UTF-8', 'TERM': 'tmux-256color', 'SHELL': '/bin/sh'}
        for key in ('ASAN_OPTIONS', 'UBSAN_OPTIONS'):
            if key in os.environ:
                env[key] = os.environ[key]
        base = [tmux, '-S', str(workspace / 'socket'), '-f', '/dev/null']

        def command(*args):
            return subprocess.check_output([*base, *args], env=env, stderr=subprocess.STDOUT, text=True, timeout=3)

        def capture():
            return command('capture-pane', '-p', '-t', 'mu:0.0')

        def wait(name, predicate):
            deadline = time.monotonic() + 8
            while True:
                text = capture()
                if predicate(text):
                    evidence['screens'][name] = text
                    return text
                assert time.monotonic() < deadline, (name, text)
                time.sleep(0.02)

        def text(value):
            command('send-keys', '-t', 'mu:0.0', '-l', value)

        def keys(*values):
            command('send-keys', '-t', 'mu:0.0', *values)

        # A fixed, fully quoted command isolates both shell startup and the child
        # environment. The tmux server/socket belongs only to this test.
        launch = 'exec ' + shlex.join(['/usr/bin/env', '-i', *[f'{k}={v}' for k, v in env.items()],
                                      binary, '--demo', '-C', root, '--allow-read', '--allow-write'])
        try:
            command('new-session', '-d', '-s', 'mu', '-x', '100', '-y', '50', '-c', root, launch)
            command('set-window-option', '-t', 'mu:0', 'remain-on-exit', 'on')
            wait('ready', lambda s: 'READY   Offline' in s)
            server, child = command('display-message', '-p', '-t', 'mu:0.0', '#{pid} #{pane_pid}').split()
            stat = Path('/proc') / child / 'stat'
            parent = stat.read_text().rsplit(')', 1)[1].split()[1]
            evidence.update(server_pid=int(server), pane_pid=int(child), parent_pid=int(parent))
            assert parent == server, (parent, server)
            text('甲乙\nx\n甲乙'); keys('Left', 'Up', 'Up'); text('Z')
            wait('wide-edit', lambda s: '› 甲Z乙\n   x\n   甲乙' in s)
            keys('C-u'); text('read alpha'); keys('Enter')
            wait('read', lambda s: 'TMUX_REAL_FACT' in s and 'COMPLETED   Run 1   Verify the result' in s)
            keys('C-p')
            wait('recall', lambda s: s.splitlines()[-3].strip() == '› read alpha' and s.count('› read alpha') == 2)
            keys('C-u'); text('/tools full'); keys('Enter')
            wait('expanded', lambda s: 'Tools: full' in s and '  | TMUX_REAL_FACT' in s)
            text('write guarded TMUX_WRITE'); keys('Enter')
            approval = wait('approval', lambda s: '! Review request' in s and re.search(r'yes 2:\d+ [a-f0-9]{16}', s))
            challenge = re.search(r'yes 2:\d+ [a-f0-9]{16}', approval).group(0)
            assert '"path":"guarded"' in approval and '"content":"TMUX_WRITE"' in approval
            assert not (workspace / 'guarded').exists()
            command('resize-window', '-t', 'mu:0', '-x', '60', '-y', '16')
            wait('resized', lambda s: len(s.splitlines()) == 16 and
                 'APPROVAL' in s.splitlines()[-5] and '─' * 50 in s.splitlines()[-4] and
                 s.startswith(' μ ') and challenge in '\n'.join(s.splitlines()[1:-5]))
            command('resize-window', '-t', 'mu:0', '-x', '100', '-y', '50')
            wait('restored-size', lambda s: len(s.splitlines()) == 50 and
                 'APPROVAL' in s.splitlines()[-5] and '! Review request' in s and challenge in s)
            text(challenge); keys('Enter')
            wait('write', lambda s: 'COMPLETED   Run 2   Verify the result' in s and '"applied":true' in s)
            assert (workspace / 'guarded').read_text() == 'TMUX_WRITE'
            text('/queue add read guarded'); keys('Enter', 'H')
            wait('queue-held', lambda s: 'Q1/4 held-draft' in s and '↳ 1. read guarded' in s)
            keys('C-u')
            wait('queue-completed', lambda s: 'COMPLETED   Run 3   Verify the result' in s and
                 '[observation turn=3 request=2 OK]' in s and '  | TMUX_WRITE' in s.split('[observation turn=3 request=2 OK]')[1])
            text('/quit'); keys('Enter')
            deadline = time.monotonic() + 8
            evidence['exit_observations'] = []
            while True:
                state = command('display-message', '-p', '-t', 'mu:0.0', '#{pane_dead} #{pane_dead_status}').strip()
                if not evidence['exit_observations'] or state != evidence['exit_observations'][-1]:
                    evidence['exit_observations'].append(state)
                # Closing the PTY can mark a pane dead before SIGCHLD supplies
                # its status. EOF alone is not proof of successful process exit.
                if state.startswith('1 ') and len(state.split()) == 2:
                    evidence['exit_status'] = int(state.split()[1])
                    break
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.02)
            # Sample before server cleanup. A missing pane status remains
            # unknown even if the kernel has already released the process.
            try:
                evidence['unreaped_process'] = stat.read_text()
                evidence['reaped'] = False
            except FileNotFoundError:
                evidence['reaped'] = True
            if evidence['exit_status'] is None:
                raise AssertionError(('tmux did not publish child exit status', evidence['exit_observations']))
            evidence['screens']['after-exit'] = capture()
            assert state == '1 0' and evidence['reaped'], (state, evidence['reaped'])
        finally:
            try:
                subprocess.run([*base, 'kill-server'], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=3)
            finally:
                if len(sys.argv) > 2:
                    Path(sys.argv[2]).write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + '\n')
    print(evidence['version'] + ': actual pane rendering, wide editing, recall, views, resize, approval, queue and exit passed')


if __name__ == '__main__':
    main()
