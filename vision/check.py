"""Three independent TUI sessions. Never log credentials, request bodies, or raw terminal data online."""
import base64, contextlib, fcntl, hashlib, io, json, os, pty, re, select, signal, struct
import subprocess, sys, tempfile, termios, time
from pathlib import Path
from PIL import Image

ROOT = Path.cwd()
BIN = str(ROOT / 'build/mu_vision_check')
RESULT = ROOT / 'evidence'
CASES = [('A', '7382'), ('B', '5916'), ('C', '无图')]
QUESTION = '只返回图片中的四位数字。如果没有收到图片，回答“无图”。不要调用工具。'
BASE = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'}
MODE, = sys.argv[1:]
KEY = os.environ.pop('MU_DEEPSEEK_API_KEY', '')
if not __debug__ or MODE not in ('inspect', 'live') or bool(KEY) != (MODE == 'live'):
    sys.exit('Invalid mode or credential state')
os.umask(0o077)


@contextlib.contextmanager
def private_display(png):
    with subprocess.Popen(['Xvfb', '-displayfd', '1', '-screen', '0', '640x400x24', '-nolisten', 'tcp'],
                          stdout=subprocess.PIPE, env=BASE) as display:
        clip = None
        try:
            assert select.select([display.stdout], [], [], 7)[0]
            number = int(display.stdout.readline())
            env = dict(BASE, DISPLAY=':' + str(number))
            if png:
                args = ['xclip', '-selection', 'clipboard', '-target', 'image/png']
                clip = subprocess.Popen(args + ['-in', '-quiet'], stdin=subprocess.PIPE,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
                clip.stdin.write(png)
                clip.stdin.close()
                time.sleep(.2)
                assert subprocess.check_output(args + ['-out'], env=env, timeout=5) == png
            yield env
        finally:
            if clip:
                clip.terminate()
                clip.wait(timeout=4)
            display.terminate()


def run_tui(case, png, display, workspace, home):
    request = RESULT / (case + '.request')
    report = RESULT / (case + '.report')
    args = [BIN, 'tui', '--provider', 'deepseek', '--model', 'deepseek-flash',
            '--requests', '1', '--steps', '1', '-C', workspace]
    env = dict(display, HOME=home, TERM='xterm-256color', NO_COLOR='1',
               MU_DEEPSEEK_API_KEY=KEY or 'offline-placeholder', MU_CHECK_MODE=MODE,
               MU_CHECK_REQUEST=str(request), MU_CHECK_REPORT=str(report))
    assert not list(Path(workspace).iterdir())
    pid, fd = pty.fork()
    if not pid:
        try:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack('HHHH', 32, 150, 0, 0))
            os.chdir(workspace)
            os.execve(BIN, args, env)
        finally:
            os._exit(127)
    data = bytearray()
    closed = False

    def pump():
        if select.select([fd], [], [], .025)[0]:
            data.extend(os.read(fd, 65536))
            assert len(data) < 8388608

    def expect(keys, markers, seconds=8):
        start = len(data)
        deadline = time.monotonic() + seconds
        if keys:
            assert os.write(fd, keys) == len(keys)
        while not any(m in data[start:] for m in markers):
            if time.monotonic() >= deadline:
                raise TimeoutError('No expected TUI event: ' + str(markers))
            pump()
        until = time.monotonic() + .15
        while time.monotonic() < until:
            pump()
        return bytes(data[start:])

    try:
        expect(None, [b'READY'])
        for command in [b'/permissions write off\r', b'/permissions exec off\r']:
            expect(command, [b'Permissions updated'])
        if png:
            expect(b'\x16', [b'bytes  clipboard  |  Resent until /new'])
        else:
            assert b'Resent until /new' not in data
        assert not report.exists() and (request.exists() == (MODE == 'live'))
        frame = expect(QUESTION.encode() + b'\r', [b'COMPLETED   Run 1', b'MODEL FAILURE',
                       b'HOST FAILURE', b'BUDGET EXHAUSTED', b'FRONTEND FAILURE'], 160)
        answer = 'OFFLINE_ONLY'
        if MODE == 'live':
            if not report.is_file():
                raise RuntimeError('Request blocked before dispatch')
            result = json.loads(report.read_bytes())
            print('LIVE', case, json.dumps(result, ensure_ascii=False), flush=True)
            assert result['calls'] == 1 and result['transport'] == 0
            assert result['request_bytes'] == request.stat().st_size
            # An image schema rejection is a failed case. Preserve the independent text control.
            assert result['http'] == 200 or (png and result['http'] in (400, 422))
            answer = result['answer'] if result['http'] == 200 else 'rejected'
        if answer == 'rejected':
            assert b'COMPLETED   Run 1' not in frame
        else:
            assert b'COMPLETED   Run 1' in frame and b'HTTP 1/1' in frame
        if answer not in ('other', 'rejected'):
            assert re.search(r'•\s+' + re.escape(answer) + r'(?:\s|\x1b|$)', frame.decode(errors='replace'))
        assert not list(Path(workspace).iterdir())
        os.write(fd, b'\x04')
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                closed = True
                assert os.waitstatus_to_exitcode(status) == 0
                return answer
            time.sleep(.02)
        raise TimeoutError('TUI exit')
    except BaseException:
        if MODE == 'inspect':
            print(re.sub(r'\x1b\[[0-9;?]*[a-zA-Z]', '', data.decode(errors='replace'))[-720:])
        raise
    finally:
        if not closed:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
        os.close(fd)


def verify(case, png):
    raw = (RESULT / (case + '.request')).read_bytes()
    request = json.loads(raw)
    assert request['model'] == 'deepseek-flash'
    assert [m['role'] for m in request['messages']] == ['system', 'user']
    assert [t['function']['name'] for t in request['tools']] == ['read_file']
    assert 'offline-placeholder' not in str(request)
    part = request['messages'][1]['content']
    expected = {'task': QUESTION, 'workspace_rules': None}
    pixels = 'none'
    if png:
        assert [p['type'] for p in part] == ['text', 'image_url']
        assert set(part[0]) == {'type', 'text'} and set(part[1]) == {'type', 'image_url'}
        assert set(part[1]['image_url']) == {'url'}
        prefix, encoded = part[1]['image_url']['url'].split(',', 1)
        assert prefix == 'data:image/png;base64'
        data = base64.b64decode(encoded, validate=True)
        with Image.open(io.BytesIO(png)) as a, Image.open(io.BytesIO(data)) as b:
            assert a.format == b.format == 'PNG' and a.size == b.size
            rgba = a.convert('RGBA').tobytes()
            assert rgba == b.convert('RGBA').tobytes()
            pixels = hashlib.sha256(rgba).hexdigest()
            assert pixels == {'A': 'e3be27e2fe24338cb4595581e9ce4735202fb3908671e79f350c3dc9363bc5d3',
                              'B': '071ebb4903fc5874e182cc1a07885cb7ace659737ecd0b32bd20dbdbe5e54cbf'}[case]
        expected['png_bytes'] = len(data)
        assert json.loads(part[0]['text']) == expected
    else:
        assert json.loads(part) == expected
    request['messages'][1]['content'] = QUESTION
    assert all(n not in str(request) for _, n in CASES[:2])
    # Allow only the verified system message, question, read-only tool and parameters.
    assert hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest() == (
        '9a6ec6b1b8bdd0b24d67473e006763b5ef713b3d6eb5268d3dfb10d365ee7ea6')
    if MODE == 'inspect':
        print('INSPECT', case, 'request_bytes', len(raw), 'png_bytes', expected.get('png_bytes', 0),
              'pixels_sha256', pixels, 'request_sha256', hashlib.sha256(raw).hexdigest(), flush=True)
    return request, pixels


def verify_all():
    checked = [verify(c, source[c]) for c, _ in CASES]
    assert checked[0][0] == checked[1][0] == checked[2][0]
    assert len(set(pixels for _, pixels in checked)) == 3


source = {c: (ROOT / 'vision' / (c + '.png')).read_bytes() if c != 'C' else None for c, _ in CASES}
if MODE == 'inspect':
    RESULT.mkdir()
else:
    verify_all()
    (RESULT / 'started').touch(exist_ok=False)
correct = 0
for case, target in CASES:
    with private_display(source[case]) as display, tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as home:
        observed = run_tui(case, source[case], display, root, home)
        correct += observed == target
        print('TUI', MODE, case, 'status', 'rejected' if observed == 'rejected' else 'completed', 'answer_match', observed == (target if MODE == 'live' else 'OFFLINE_ONLY'), flush=True)
if MODE == 'inspect':
    verify_all()
    print('OFFLINE PREFLIGHT OK. Zero external requests.', flush=True)
else:
    print('LIVE matched', correct, 'of 3. No retries.', flush=True)
    assert correct == 3
