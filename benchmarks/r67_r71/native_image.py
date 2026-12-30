"""Add only pinned packages, reviewed public adapters and a single client's entry to a Linux image."""
import hashlib
import json
from pathlib import Path

from clients import preflight


HERE = Path(__file__).resolve().parent
RELEASE = {'pi': '1.12.0', 'codex': '0.180.0'}
# The 0.180.0 unknown-model preset uses include_str!("../prompt.md").
# Verify those exact bytes from the already locked package. No new input
# or instruction template is introduced when enabling its patch handler.
PROMPT = (b'You are a coding agent running in the Codex CLI', 20903,
          'ac8ae107a0d72fe3476b430afb161ea4e67da2e446d778aefc44828160559807')
MODULES = {
    'clients': (*preflight.CLI_MODULES, 'guest.py', 'joint_project.py', 'native_project.py', 'native_shell.py',
                'native_channel.py', 'native_frames.py', 'attempt_wire.py'),
    'goal': ('cli_request.py', 'cli_scope.py', 'journal.py', 'meter.py', 'native_review.py',
             'native_scope.py', 'streaming.py'),
    'live': ('deep_swe.py', 'runner.py', 'preflight.py'),
    'r67_r71': ('native_console.py', 'native_guest.py', 'native_view.py', 'native_control.py'),
}


def _catalog(binary):
    """Mirror model_info_from_slug, opting into only the official freeform patch tool."""
    prefix, size, pin = PROMPT
    pos = binary.find(prefix)
    while pos != -1:
        text = binary[pos:pos+size]
        if hashlib.sha256(text).hexdigest() == pin:
            break
        pos = binary.find(prefix, pos+len(prefix))
    else:
        raise ValueError('pinned Codex instructions unavailable')
    model = dict(slug='deepseek-flash', display_name='deepseek-flash', supported_reasoning_levels=[],
                 shell_type='unified_exec', visibility='none', supported_in_api=True, priority=99,
                 model_messages=dict(instructions_template=text.decode()), include_apps_usage_instructions=False,
                 default_reasoning_summary='auto', support_verbosity=False, apply_patch_tool_type='freeform',
                 truncation_policy=dict(mode='bytes', limit=10000), context_window=272000,
                 max_context_window=272000, effective_context_window_percent=95, experimental_supported_tools=[])
    return json.dumps(dict(models=[model]), sort_keys=True).encode()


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
    hashes = {}

    class ClientFiles:
        # Keep the verified image below the guest's tmpfs limit. No second
        # client, shell or unrelated tool is installed in the active role.
        def add(self, path, mode, data):
            if path.startswith('clients/codex/') == (client == 'codex'):
                if path in image.seen:
                    raise ValueError('duplicate client input')
                image.add(path, mode, data)
                if path == 'clients/codex/bin/codex':
                    catalog = _catalog(data)
                    hashes['r71/catalog.json'] = [0o100444, hashlib.sha256(catalog).hexdigest()]
                    image.add('r71/catalog.json', 0o100444, catalog)
    pins = preflight.packages(cache, ClientFiles(), arch='x86_64')
    if client == 'codex' and 'r71/catalog.json' not in hashes:
        raise ValueError('missing Codex catalog')
    image.add('r71/passwd', 0o100444, b'root:x:0:0:root:/root:/bin/sh\nmu:x:1000:1000:mu:/tmp/home:/bin/bash\n'
              b'pi:x:1003:1003:pi:/nonexistent:/bin/bash\ncodex:x:1004:1004:codex:/nonexistent:/bin/bash\n')
    image.add('r71/group', 0o100444, b'root:x:0:\nmu:x:1000:\npi:x:1003:\ncodex:x:1004:\n')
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


def verify(cache, client, version):
    """Check the frozen package, entry points and adapters without writing an image.

    The caller binds the trial manifest to the executor. The guest measures
    the effective launch configuration at admission.
    """
    from clients.guest import ENTRY
    from . import verify_plan

    if client not in RELEASE or type(version) is not dict or version.get('entry') != client:
        raise ValueError('wrong native client')
    verify_plan.native_version(version)
    executable = ENTRY[client][0].removeprefix('/')
    targets = {ENTRY[client][-1].removeprefix('/'): version['binary_sha256']}
    if client == 'pi':
        targets[executable] = version['node_sha256']

    class Inventory:
        # One install pass. Retain names only, even for the large Codex binary.
        def __init__(self):
            self.seen = set()

        def add(self, name, mode, data):
            if name in self.seen or (name == executable and mode != 0o100755):
                raise ValueError('invalid native image entry')
            self.seen.add(name)
            if name in targets and hashlib.sha256(data).hexdigest() != targets[name]:
                raise ValueError('changed native binary')

    inventory = Inventory()
    pin = install(inventory, cache, client)
    if not targets.keys() <= inventory.seen or pin != {
            k: version[k] for k in ('entry', 'release', 'source_sha256', 'adapter_sha256')}:
        raise ValueError('changed native packages or adapters')
