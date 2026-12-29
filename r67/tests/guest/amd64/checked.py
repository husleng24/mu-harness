"""Pack trusted source and run the R67 offline job only on a disposable KVM guest."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import matrix


def sources():
    root = HERE.parents[2]
    files = {}
    for name in (*matrix.PRODUCT, 'tests', 'examples', 'benchmarks/r67_r71/model_wire.py',
                 'benchmarks/r67_r71/model_post.c', 'benchmarks/r67_r71/guest_controls.py'):
        path = root/name
        if not path.exists():
            continue
        for item in sorted(path.rglob('*')) if path.is_dir() else [path]:
            if item.is_symlink():
                raise ValueError('linked input')
            if item.is_file() and item.name != '.DS_Store' and '__pycache__' not in item.parts:
                files[item.relative_to(root).as_posix()] = (0o100755 if item.stat().st_mode & 0o111
                                                            else 0o100644, item.read_bytes())
    return files


def execute(client):
    if os.getuid() == 0 or not os.access('/dev/kvm', os.R_OK | os.W_OK):
        raise SystemExit('requires non-root KVM runner')
    boot = matrix.boot
    args = boot.command(8192, 2, None, kvm=True)
    source = sources()
    manifest = {name: [mode, len(data), matrix.launch.digest(data)] for name, (mode, data) in source.items()}
    kernel = next(pin for pin, name in map(str.split, (HERE/'alpine.lock').read_text().splitlines())
                  if name == 'vmlinuz-virt')
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder/'kernel').write_bytes(matrix.launch.checked(client/'inputs/vmlinuz-virt', kernel))
        with (folder/'initrd.cpio').open('x+b') as stream:
            _, seen = matrix.base_image(stream, source, manifest, client, install=True)
            tail = matrix.launch.Initramfs(stream)
            tail.seen = seen
            tail.add('job', 0o100755, b'#!/bin/sh\nexec /usr/bin/python3 -IBS /src/benchmarks/r67_r71/guest_controls.py\n')
            tail.add('suite', 0o100644, b'r67\n')
            tail.add('privileged', 0o100600)
            tail.finish()
            stream.seek(0)
            print('IMAGE', hashlib.file_digest(stream, 'sha256').hexdigest(), flush=True)
        print('SOURCE', matrix.launch.digest(matrix.canonical(manifest)), flush=True)
        result = subprocess.run(args, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'},
                                timeout=900)
        report = matrix.summary(result.stdout, result.returncode)
        print('LOG', report['log_sha256'])
        # Only allow status lines from a synthetic control. Never publish raw console text.
        lines = result.stdout.decode(errors='replace').splitlines()
        for line in lines:
            if re.fullmatch(r'(?:R67 [a-zA-Z0-9_, .:=/-]{1,500}|GUEST_EXIT=\d+|(?:populated|frozen) [01])', line):
                print(line)
            elif match := re.search(r'File ".*?/([a-zA-Z0-9_]+.py)", line (\d+)', line):
                print('FRAME', *match.groups())
            elif match := re.match(r'(\w+(?:Error|Expired)):', line):
                print('STOP', match[1])
            elif line.startswith('REPAIR '):
                receipt = json.loads(line[7:])
                if (set(receipt) == {'input_sha256', 'file_sha256', 'policy_sha256', 'patch_sha256',
                                     'before', 'after', 'rebuilt', 'error_preserved', 'settled_only_match',
                                     'export_approved', 'user_preserved'} and
                        all(type(v) in (int, bool) or re.fullmatch('[0-9a-f]{64}', v) for v in receipt.values())):
                    print('REPAIR', matrix.canonical(receipt).decode())
        if not matrix.complete(report) or lines.count('R67 PASS') != 1:
            raise SystemExit('incomplete guest controls')


if __name__ == '__main__':
    execute(Path(sys.argv[1]))
