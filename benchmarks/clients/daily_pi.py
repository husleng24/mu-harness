"""Pinned Pi in one disposable daily-use guest. No provider keys or host commands."""
import json
from pathlib import Path
import re

from clients import guest
from goal import streaming
from r67_r71 import native_console

EXTENSION = '/daily_pi.mjs'


def assets():
    """Install alongside native_image.install(..., 'pi'), with /r71 on sys.path."""
    return {EXTENSION: (0o100644, Path(__file__).with_suffix('.mjs').read_bytes())}


def command(home, url, task, tokens, requests=70, *, shell_fd):
    """Use an empty, private Pi home. The guest enforces requests and the deadline."""
    endpoint = re.fullmatch(r'(http://127\.0\.0\.1:([1-9][0-9]{0,4}))/v1/chat/completions', url)
    if isinstance(task, bytes):
        task = task.decode()
    guest.check(endpoint and int(endpoint[2]) <= 65535 and type(task) is str and task and '\0' not in task
                and type(tokens) is int and 1 <= tokens <= 65536
                and type(requests) is int and 1 <= requests <= 70
                and type(shell_fd) is int and shell_fd >= 3, 'invalid daily Pi configuration')
    home = Path(home)
    home.mkdir(mode=0o700, exist_ok=True)
    guest.check(home.resolve(strict=True) == home and not any(home.iterdir()) and not home.stat().st_mode & 0o077,
                'nonempty or unsafe Pi home')
    env, argv, _ = guest.settings('pi', home, endpoint[1])
    models = home/'models.json'
    config = json.loads(models.read_bytes())
    model, = config['providers']['fixture']['models']
    model.update(contextWindow=1048576, maxTokens=tokens)
    models.write_text(guest.compact(config))
    settings = home/'settings.json'
    settings.write_text(guest.compact(dict(retry=dict(enabled=False, provider=dict(maxRetries=0)))))
    for path in (models, settings):
        path.chmod(0o444)
    env['MU_PI_FD'] = str(shell_fd)
    guest.check(argv[-2:] == ['--', guest.PROMPT], 'different Pi preset')
    # Without this explicit extension there must be no local Bash fallback.
    argv[-2:] = ['--no-builtin-tools', '--no-prompt-templates', '--no-themes', '--no-approve',
                  '--extension', EXTENSION, '--', task]
    return env, argv


def chat(body, tokens=65536):
    """Validate the actual Pi tool set, model and effort before the external meter."""
    try:
        return native_console._upstream('pi', body, tokens)[1]
    except (KeyError, AttributeError, TypeError, RecursionError, ValueError):
        raise ValueError('invalid daily Pi request') from None


def emit(handler, raw, upstream):
    """Send only a complete, already settled provider reply to the local streaming CLI."""
    wire = streaming.frames('chat', upstream)
    handler.send_response(200)
    handler.send_header('Content-Type', 'text/event-stream')
    handler.send_header('Content-Length', str(len(wire)))
    handler.end_headers()
    handler.wfile.write(wire)
