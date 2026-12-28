"""Fresh, disconnected x86-64 KVM boots for the full product and repository suites."""
import ast
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import boot
import launch

SUITES = ('baseline', 'tools', 'store', 'environment', 'repository', 'repository-store', 'supervisor')
PRODUCT = ('CMakeLists.txt', 'adapters', 'app', 'cmake', 'environment', 'host', 'include', 'mukernel', 'third_party')
SUPPORT = ('AGENTS.md', 'examples', 'tests', 'benchmarks/decision', 'benchmarks/live', 'scripts',
           'benchmarks/harbor/worker.c', 'benchmarks/harbor/delivery.sh')
ROOT = HERE.parents[2]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def canonical(item):
    return json.dumps(item, sort_keys=True, separators=(',', ':')).encode()


def selected(name):
    if name.startswith('tests/guest/'):
        return name in ('tests/guest/supervisor.py', 'tests/guest/verify.sh')
    if name.startswith('benchmarks/decision/evidence/refactor/'):
        return False
    return any(name == p or name.startswith(p+'/') for p in (*PRODUCT, *SUPPORT))


def files(root, manifest):
    """Resolve exactly the measured source inputs, including already public historical controls."""
    result = {}
    for name, (mode, size, digest) in manifest.items():
        require(selected(name) and not set(name.split('/')) & {'', '.', '..'}
                and mode in (0o100644, 0o100755), 'unknown source')
        if name.split('/')[0] in PRODUCT:
            base = root/'benchmarks/clients/sources/mu-b'
        elif name in ('tests/guest/supervisor.py', 'tests/guest/verify.sh'):
            base = root
        else:
            overlay = root/'benchmarks/clients/verification'
            base = overlay if (overlay/name).is_file() else root
        path = base/name
        require(path.resolve(strict=True) == path and path.is_file()
                and bool(path.stat().st_mode & 0o111) == bool(mode & 0o111), 'unmatched source mode')
        result[name] = mode, launch.checked(path, digest, size)
    return result


def base_image(stream, source, manifest, client, *, install=False):
    image = launch.Initramfs(stream)
    image.system(client/'inputs', client/'runtime', arch='x86_64')
    image.add('usr/bin/setsid', stat.S_IFLNK | 0o777, b'busybox')
    for path, (mode, data) in source.items():
        image.add('src/'+path, mode, data)
    image.add('manifest.json', 0o100644, canonical(manifest))
    for name, mode in [('init', 0o100755), ('worker.py', 0o100644)]:
        data = (HERE.parent/name).read_bytes()
        if install and name == 'worker.py':
            end = b'os.execv("/job", ["/job"])\n'
            require(data.endswith(end), 'unexpected guest worker')
            data = data[:-len(end)]+b'os.execv("/usr/bin/python3", ["python3", "-IB", "/setup.py"])\n'
        image.add(name, mode, data)
    if install:
        image.add('setup.py', 0o100600, (HERE/'repository_setup.py').read_bytes())
        image.add('patchelf', 0o100700, Path('/usr/bin/patchelf').read_bytes())
    return stream.tell(), image.seen.copy()


def finish_image(stream, base, suite):
    """Keep the immutable system prefix. Rebuild the complete job suffix before each boot."""
    require(suite in SUITES, 'unknown guest suite')
    offset, seen = base
    stream.seek(offset)
    stream.truncate()
    image = launch.Initramfs(stream)
    image.seen = seen.copy()
    job = 'supervisor.py' if suite == 'supervisor' else 'verify.sh'
    script = (HERE.parent/job).read_bytes()
    if suite == 'baseline':
        marker = b'ctest --test-dir "$b" --show-only=json-v1'
        require(script.count(marker) == 1, 'unexpected verification order')
        script = script.replace(marker, b'''for n in {1..40}; do
    python3 -B tests/tui_restricted.py "$b/mu"
    echo "DRAFT_OK $n"
done
'''+marker)
    image.add('job', 0o100755, script)
    image.add('suite', 0o100644, (suite+'\nclean\n').encode())
    if suite.startswith('repository') or suite == 'supervisor':
        image.add('privileged', 0o100600)
    image.finish()
    stream.flush()


LINES = re.compile(
    r'(?:(?:SOURCE|CTEST)_VERIFIED \d+ [0-9a-f]{64}|(?:BUILD_SECONDS|SUITE_SECONDS|GUEST_EXIT)=\d+'
    r'|(?:populated|frozen) [01]|Linux [\w. ():+/#-]* x86_64 [\w /-]+|glibc [\d.]+'
    r'|uid=1000\(mu\) gid=1000\(mu\) groups=1000\(mu\)|NoNewPrivs:\s+1'
    r'|CLI source help=0 update=1|fixture=\d+ answer=\d+|PROBE default=0 custom=0'
    r'|(?:decision|keep) (?:offline decisions=4 completed=True approved=True bytes=True readback=True'
    r'|independent_checks=2)|All trial tables, interruption inventories and long-task receipts match\.'
    r'|Ran \d+ tests? in [\d.]+s|OK|PASS (?:[a-z0-9-]+|supervisor dedicated guest)'
    r'|self-build files=\d+ decisions=\d+ approved=\d+'
    r'|self-fix(?:ed)? \d+ \d+ patch \d+|[0-9a-f]{64}  /tmp/build/mu(?:-minimal)?'
    r'|\d+/\d+ Test\s+#\d+: [\w.+-]+ +\.+ *(?:Passed|\*\*\*Failed) +[\d.]+ sec)')
LONG = set('storage mode files width variant scenario budget calls request_bytes peak_request_bytes '
           'shared_prefix_bytes archived host_error memory_error expected selected'.split())
CHAT = set('history width quote_every recovered stop calls dispatches peak total native_requests rebuilds digest'.split())
CLEAN = set('started empty removed unmounted pids_peak memory_peak cpu_usec exit ok errors reason'.split())


def summary(raw, code):
    """Keep only recognized test outputs. Discard free-form guest diagnostics."""
    lines = raw.decode('utf-8', errors='replace').splitlines()
    selected = []
    for i, line in enumerate(lines):
        text = line.strip()
        if re.fullmatch(r'LOADER (?:bash (?:original missing|and cc verified [1-9]\d*)|linker original missing|restricted compile and run verified)', text):
            selected.append(text)
        elif match := re.search(r'/(test_\w+\.c):(\d+): check failed:', text):
            selected.append('check '+match[1]+' '+match[2])
        elif match := re.search(r'File "/(?:src/)?([a-z_./]+\.py)", line (\d+)', text):
            if match[1] in ('setup.py', 'tests/coding/repository.py', 'worker.py', 'tests/tui_restricted.py', 'tests/tui_pty.py'):
                selected.append('frame '+match[1]+' '+match[2])
        elif match := re.match(r'(ValueError|CalledProcessError|FileNotFoundError|OSError|TimeoutExpired): ', text):
            selected.append('stopped '+match[1])
        elif re.fullmatch(r'DRAFT_OK [0-9]{1,2}', text):
            selected.append(text)
        elif match := re.match(r'^(AssertionError|FileNotFoundError|OSError|TimeoutExpired)(?:$|:)', text):
            selected.append('draft interrupted '+match[1])
        elif LINES.fullmatch(text):
            selected.append(text)
        elif text in ('memory.peak', 'pids.peak') and i+1 < len(lines) and lines[i+1].isdigit():
            selected.append(text+' '+lines[i+1])
        elif match := re.search(r'NEEDED.*\[(lib(?:a|ub)san)\.so[.\d]*\]', text):
            selected.append('linked '+match[1])
        elif text.startswith('{') and text.endswith('}'):
            try:
                row = json.loads(text)
            except ValueError:
                continue
            if type(row) is dict and (set(row) in (LONG, LONG-{'selected'}, CHAT)):
                selected.append(canonical(row).decode())
        elif match := re.fullmatch(r'supervisor (small|build|wrong) (\{.{1,600}\})', text):
            row = ast.literal_eval(match[2])
            if type(row) is dict and set(row) == CLEAN and row['errors'] == []:
                selected.append(canonical(dict(row, profile=match[1])).decode())
    return dict(exit=code, log_sha256=launch.digest(raw), observed=selected)


def complete(item):
    lines = item['observed']
    return (item['exit'] == 0 and [line for line in lines if line.startswith(('populated ', 'frozen ', 'GUEST_EXIT='))]
            == ['populated 0', 'frozen 0', 'GUEST_EXIT=0'])


def run(client, report, *, repository_only=False):
    require(platform.system() == 'Linux' and platform.machine() == 'x86_64' and os.getuid() != 0
            and os.access('/dev/kvm', os.R_OK | os.W_OK) and not report.exists(), 'missing unprivileged KVM')
    plan = json.loads((ROOT/'benchmarks/clients/matrix.json').read_bytes())
    manifest = plan['source']
    source = files(ROOT, manifest)
    pins = {name: digest for digest, name in (line.split() for line in (HERE/'alpine.lock').read_text().splitlines())}
    kernel = launch.checked(client/'inputs/vmlinuz-virt', pins['vmlinuz-virt'])
    args = boot.command(8192, 2, None, kvm=True)
    report.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder/'kernel').write_bytes(kernel)
        with (folder/'initrd.cpio').open('x+b') as stream:
            base = base_image(stream, source, manifest, client, install=repository_only)
            for suite in (SUITES[4:] if repository_only else SUITES):
                if not repository_only and suite == SUITES[4]:
                    stream.seek(0)
                    stream.truncate()
                    base = base_image(stream, source, manifest, client, install=True)
                finish_image(stream, base, suite)
                with (folder/'initrd.cpio').open('rb') as file:
                    image = hashlib.file_digest(file, 'sha256').hexdigest()
                print('Starting', suite, image, flush=True)
                start = time.monotonic_ns()
                result = subprocess.run(args, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'},
                                        timeout=1800)
                item = summary(result.stdout, result.returncode)
                item.update(suite=suite, commit=plan['commit'], source_sha256=launch.digest(canonical(manifest)),
                            arch='x86_64', accelerator='kvm', initrd_sha256=image,
                            host_elapsed_ms=(time.monotonic_ns()-start)//1000000)
                if suite in SUITES[4:]:
                    item['installer_sha256'] = launch.digest(Path('/usr/bin/patchelf').read_bytes())
                (report/(suite+'.json')).write_bytes(canonical(item)+b'\n')
                require(complete(item), 'unconfirmed guest termination in '+suite)
                print('Verified exit and cleanup', suite, item['host_elapsed_ms'], flush=True)


if __name__ == '__main__':
    require(sys.argv[3:] in ([], ['--repository-only']), 'invalid selection')
    run(Path(sys.argv[1]), Path(sys.argv[2]), repository_only=len(sys.argv) == 4)
