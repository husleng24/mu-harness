"""Explicit Mac TCG deployment for a single disconnected Linux guest at a time."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import file_digest
import io
import os
from pathlib import Path
import platform
import stat

from . import local_inputs

# Leave headroom for directory entries and filesystem block rounding.
DISK = (1536 - 1) * 1024**2


def _require(ok):
    if not ok:
        raise ValueError('invalid local guest deployment')


class _Image(io.BufferedRandom):
    """Bound the CPIO writer before it can consume the rest of the host volume."""

    def __init__(self, path, limit):
        super().__init__(io.FileIO(os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600), 'r+'))
        self.limit = limit

    def write(self, data):
        _require(len(data) <= self.limit-self.tell())
        return super().write(data)


@dataclass(frozen=True)
class Local:
    """The caller freezes tool, library and firmware identities before opening a job."""
    qemu: Path
    firmware: Path
    qemu_sha256: str
    libraries: Path | None = field(default=None, kw_only=True)

    def environment(self):
        _require(platform.system() == 'Darwin' and platform.machine() == 'arm64' and os.getuid() != 0)
        root = Path.home()/'.mu-r67-private/qemu'
        for directory in (root.parent, root):
            info = directory.lstat()
            _require(directory.resolve(strict=True) == directory and stat.S_ISDIR(info.st_mode)
                     and info.st_uid == os.getuid() and not info.st_mode & 0o077)
        for path in (self.qemu, self.firmware, self.libraries):
            if path is not None:
                _require(path.resolve(strict=True).is_relative_to(root/'tool'))
        _require(self.firmware.is_dir() and self.qemu.is_file() and os.access(self.qemu, os.X_OK)
                 and self.qemu.name == 'qemu-system-x86_64')
        with self.qemu.open('rb') as stream:
            _require(file_digest(stream, "sha256").hexdigest() == self.qemu_sha256)
        env = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}
        if self.libraries is not None:
            _require(self.libraries.is_dir() and ':' not in str(self.libraries))
            env['DYLD_LIBRARY_PATH'] = str(self.libraries)
        return env

    @contextmanager
    def image(self, boot, kernel, client):
        """Refuse stale runs. Only the two boot files belong to this invocation."""
        self.environment()
        installer = local_inputs.patchelf(client)
        args = boot.command(8192, 2, None, kvm=False)
        args[0] = str(self.qemu)
        args.extend(['-L', str(self.firmware)])
        folder = Path.home()/'.mu-r67-private/qemu/run'
        _require(0 < len(kernel) < DISK)
        folder.mkdir(mode=0o700)
        try:
            with _Image(folder/'kernel', DISK) as output:
                output.write(kernel)
            with _Image(folder/'initrd.cpio', DISK-len(kernel)) as stream:
                yield args, folder, stream, installer
        finally:
            (folder/'initrd.cpio').unlink(missing_ok=True)
            (folder/'kernel').unlink(missing_ok=True)
            folder.rmdir()


@contextmanager
def boot_log(args, limit):
    """Drain the first UART into bounded memory while the second serves the trial."""
    read_fd, write_fd = os.pipe()
    args[args.index('stdio')] = f'file:/dev/fd/{write_fd}'
    with os.fdopen(read_fd, 'rb') as reader, os.fdopen(write_fd, 'wb') as writer:
        def receive():
            with reader:
                return reader.read(limit+1)

        with ThreadPoolExecutor(max_workers=1) as capture:
            result = capture.submit(receive)

            def finish():
                writer.close()
                return result.result()

            try:
                yield (write_fd,), finish
            finally:
                writer.close()
