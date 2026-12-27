"""Install the trusted Debian toolchain under the three directories admitted by mu_runtime."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

OLD = '/lib64/ld-linux-x86-64.so.2'
NEW = '/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2'


def require(ok, step):
    if not ok:
        raise ValueError(step)


def specs(original):
    require(OLD in original and '*link:' in original, 'unexpected GCC defaults')
    return original.replace(OLD, NEW)


def libc_script(original):
    require(original.count(OLD) == 1 and 'AS_NEEDED' in original, 'unexpected Debian linker script')
    return original.replace(OLD, NEW)


def shell(*, compile_test=False):
    """Check loading and linking as uid 1000 without a project or host data."""
    script = 'test ! -e /lib64; '
    if compile_test:
        script += "echo 'int main(void){return 0;}' | cc -x c - -o /scratch/check; /scratch/check; "
    script += 'echo ready'
    args = ['setpriv', '--nnp', '/usr/bin/bwrap', '--unshare-all', '--unshare-user', '--unshare-cgroup',
            '--disable-userns', '--assert-userns-disabled', '--new-session', '--die-with-parent',
            '--cap-drop', 'ALL', '--clearenv', '--ro-bind', '/usr', '/runtime', '--symlink', 'runtime', '/usr',
            '--ro-bind', '/lib', '/lib', '--ro-bind', '/bin', '/bin', '--dev-bind', '/dev/null', '/dev/null',
            '--setenv', 'PATH', '/usr/bin:/bin', '--setenv', 'TMPDIR', '/scratch', '--tmpfs', '/scratch',
            '--remount-ro', '/', '--', '/bin/bash', '-ec', script]
    return subprocess.run(args, user=1000, group=1000, extra_groups=[], cwd='/', capture_output=True, timeout=10)


def interpreter(path):
    headers = subprocess.check_output(['readelf', '-lW', path], text=True)
    return next((s.split('interpreter: ')[1].strip().rstrip(']') for s in headers.splitlines()
                 if 'Requesting program interpreter: ' in s), None)


def install():
    """Before /job, relocate the compiler, its tools and the interpreter chosen for new C executables."""
    require(Path(NEW).is_file() and os.path.samefile(OLD, NEW) and interpreter('/bin/bash') == OLD,
            'different Debian layout')
    result = shell()
    require(result.returncode != 0 and not result.stdout and b'/bin/bash' in result.stderr
            and b'No such file or directory' in result.stderr, 'missing loader negative control')
    print('LOADER bash original missing', flush=True)
    count = 0
    for base in ('/usr/bin', '/usr/libexec', '/usr/lib/gcc', '/usr/lib/git-core'):
        for path in sorted(Path(base).rglob('*')):
            if path.is_symlink() or not path.is_file() or not path.stat().st_mode & 0o111 or '.so' in path.name:
                continue
            with path.open('rb') as src:
                if src.read(4) != b'\x7fELF':
                    continue
            if interpreter(path) == OLD:
                # Replace a file only in the disposable installation, never in the package cache.
                temp = path.with_name('.installed-'+path.name)
                require(not temp.exists(), 'existing temporary file')
                shutil.copyfile(path, temp)
                subprocess.run(['/patchelf', '--set-interpreter', NEW, temp], check=True)
                require(interpreter(temp) == NEW, 'unverified tool interpreter')
                temp.chmod(path.stat().st_mode & 0o777)
                temp.replace(path)
                count += 1
    lib = Path(subprocess.check_output(['gcc', '-print-libgcc-file-name'], text=True).strip()).resolve(strict=True)
    require(lib.is_relative_to('/usr/lib/gcc') and lib.name == 'libgcc.a', 'unknown compiler path')
    defaults = specs(subprocess.check_output(['gcc', '-dumpspecs'], text=True))
    with lib.with_name('specs').open('x') as file:
        file.write(defaults)
    subprocess.run(['cc', '-x', 'c', '-o', '/tmp/loader-test', '-'], input=b'int main(void){return 0;}\n', check=True)
    require(interpreter('/tmp/loader-test') == NEW, 'unverified compiler defaults')
    Path('/tmp/loader-test').unlink()
    result = shell()
    require(count > 0 and result.returncode == 0 and result.stdout == b'ready\n', 'unusable toolchain')
    print('LOADER bash and cc verified', count, flush=True)
    # Glibc's development package references the loader again as a linker
    # input. A successful compile outside the three mounts cannot prove this.
    script = Path('/usr/lib/x86_64-linux-gnu/libc.so')
    require(not script.is_symlink() and script.is_file(), 'unknown libc script')
    configured = libc_script(script.read_text())
    before = shell(compile_test=True)
    require(before.returncode != 0 and OLD.encode() in before.stderr and b'cannot find' in before.stderr,
            'missing linker negative control')
    print('LOADER linker original missing', flush=True)
    script.write_text(configured)
    after = shell(compile_test=True)
    require(after.returncode == 0 and after.stdout == b'ready\n', 'restricted link failed')
    print('LOADER restricted compile and run verified', flush=True)


if __name__ == '__main__':
    sys.path.insert(0, '/src/app/runtime')
    import supervisor
    supervisor.require_guest()
    install()
    os.execv('/job', ['/job'])
