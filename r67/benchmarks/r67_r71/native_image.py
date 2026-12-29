"""Add only pinned packages, reviewed public adapters and a single client's entry to a Linux image."""
import hashlib
import json
from pathlib import Path

from clients import preflight


HERE = Path(__file__).resolve().parent
RELEASE = {'pi': '1.12.0', 'codex': '0.180.0'}
MODULES = {
    'clients': (*preflight.CLI_MODULES, 'guest.py', 'joint_project.py', 'native_project.py', 'native_shell.py',
                'native_channel.py', 'native_frames.py', 'attempt_wire.py'),
    'goal': ('cli_request.py', 'cli_scope.py', 'journal.py', 'meter.py', 'native_review.py',
             'native_scope.py', 'streaming.py'),
    'live': ('deep_swe.py', 'runner.py', 'preflight.py'),
    'r67_r71': ('native_console.py', 'native_guest.py', 'native_view.py', 'native_control.py'),
}


def assets(client):
    if client not in RELEASE:
        raise ValueError('unknown native client')
    yield 'r71/verify_goal.py', HERE.parent/'verify_goal.py', 0o100444
    for folder, names in MODULES.items():
        for name in names:
            dest = name if name.endswith('.mjs') else f'r71/{folder}/{name}'
            yield dest, HERE.parent/folder/name, 0o100444
    if client == 'codex':
        yield 'etc/codex/hooks.json', HERE.parent/'clients/codex_hooks.json', 0o100444
        for name in ('codex-hook', 'proof-shell'):
            yield name, HERE/'native_hook.py', 0o100755


def install(image, cache, client):
    """Extend a fresh Initramfs before finish(). No download, account or archive execution.

    The caller supplies /src/app/runtime, /init, /suite, /privileged and /job.
    Bind the complete image and the returned pin in the launch registration.
    """
    if client not in RELEASE or any(p == 'clients' or p == 'r71' for p in image.seen):
        raise ValueError('unavailable client image')
    class ClientFiles:
        # Keep the verified image below the guest's tmpfs limit. No second
        # client, shell or unrelated tool is installed in the active role.
        def add(self, path, mode, data):
            if path.startswith('clients/codex/') == (client == 'codex'):
                if path in image.seen:
                    raise ValueError('duplicate client input')
                image.add(path, mode, data)
    pins = preflight.packages(cache, ClientFiles(), arch='x86_64')
    image.add('r71/passwd', 0o100444, b'root:x:0:0:root:/root:/bin/sh\nmu:x:1000:1000:mu:/tmp/home:/bin/bash\n'
              b'pi:x:1003:1003:pi:/nonexistent:/bin/bash\ncodex:x:1004:1004:codex:/nonexistent:/bin/bash\n')
    image.add('r71/group', 0o100444, b'root:x:0:\nmu:x:1000:\npi:x:1003:\ncodex:x:1004:\n')
    hashes = {}
    for name, source, mode in assets(client):
        if name in image.seen or source.resolve(strict=True) != source:
            raise ValueError('unexpected client source')
        data = source.read_bytes()
        hashes[name] = [mode, hashlib.sha256(data).hexdigest()]
        image.add(name, mode, data)
    pin = dict(entry=client, release=RELEASE[client], source_sha256=pins,
               adapter_sha256=hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest())
    image.add('r71/identity.json', 0o100444, json.dumps(pin, sort_keys=True).encode())
    return pin
