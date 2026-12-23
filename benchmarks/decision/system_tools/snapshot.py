"""Bounded read-only collection inside the container's actual mount namespace."""
import json
import os
from pathlib import Path
import stat
import sys


def collect(root):
    root = Path(root)
    pending, files, visited, total = [root], {}, 0, 0
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                visited += 1
                if visited > 128 or entry.is_symlink():
                    raise ValueError("Workspace entry or link limit")
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                    continue
                if len(files) >= 64:
                    raise ValueError("Workspace file count")
                fd = os.open(entry.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as stream:
                    before = os.fstat(stream.fileno())
                    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > 262144:
                        raise ValueError("Non-regular or excessive file")
                    raw = stream.read(262145)
                    after = os.fstat(stream.fileno())
                    if (len(raw) != before.st_size or before.st_size != after.st_size or
                            before.st_mtime_ns != after.st_mtime_ns or before.st_ctime_ns != after.st_ctime_ns):
                        raise ValueError("File changed during collection")
                total += len(raw)
                if total > 1048576:
                    raise ValueError("Workspace byte limit")
                files[str(Path(entry.path).relative_to(root))] = raw.decode("utf-8")
    return files


if __name__ == "__main__":
    try:
        result = json.dumps(collect(sys.argv[1]), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(result) > 2097152:
            raise ValueError("Encoded workspace limit")
        sys.stdout.buffer.write(result)
    except Exception:
        raise SystemExit(1)
