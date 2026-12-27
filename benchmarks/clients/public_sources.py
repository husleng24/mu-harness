"""Read the two measured source snapshots from the offline public control."""
import hashlib
import json
from pathlib import Path
import stat

HERE = Path(__file__).resolve().parent


def revisions():
    lock = json.loads((HERE / "sources.json").read_bytes())
    return {name: lock[name]["commit"] for name in ("mu-a", "mu-b")}


def snapshot(revision, case):
    lock = json.loads((HERE / "sources.json").read_bytes())
    name, = [key for key in ("mu-a", "mu-b") if lock[key]["commit"] == revision]
    root = HERE / "sources" / name
    if case != "clean" or not stat.S_ISDIR(root.lstat().st_mode):
        raise ValueError("expected an exported source directory")
    files, manifest = {}, {}
    for path in sorted(root.rglob("*")):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_size > 8*1024**2:
            raise ValueError("unexpected source type or length")
        relative = path.relative_to(root).as_posix()
        mode = 0o100755 if info.st_mode & 0o111 else 0o100644
        raw = path.read_bytes()
        files[relative] = (mode, raw)
        manifest[relative] = [mode, len(raw), hashlib.sha256(raw).hexdigest()]
    encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    if len(files) != lock[name]["count"] or hashlib.sha256(encoded).hexdigest() != lock[name]["digest"]:
        raise ValueError("source snapshot drift")
    return files
