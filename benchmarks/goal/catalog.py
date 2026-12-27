import io
from pathlib import Path
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harbor import smoke
from goal import inventory
from goal.seal import v


def checksum(files):
    """Harbor dirhash 0.5.0 name+data descriptors for regular files in memory."""
    root = {}
    for path, data in files.items():
        *dirs, leaf = path.split('/')
        node = root
        for part in dirs:
            node = node.setdefault(part, {})
        v.require(leaf not in node, 'ambiguous archive entry')
        node[leaf] = v.sha(data)

    def digest(node):
        entries = []
        for name, value in node.items():
            key = 'dirhash:'+digest(value) if isinstance(value, dict) else 'data:'+value
            entries.append(key+'\0name:'+name)
        return v.sha('\0\0'.join(sorted(entries)).encode())
    return digest(root)


def selected(path, names):
    with path.open('rb') as stream:
        raw = stream.read(3824407)
    v.require(len(raw) <= 3824406 and v.sha(raw) == inventory.ARCHIVE, 'archive digest mismatch')
    tasks = {name: {} for name in names}
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as source:
        for item in source:
            parts = item.name.split('/')
            if (item.isdir() or len(parts) < 4 or parts[:2] != ['deep-swe-'+smoke.DEEP[1], 'tasks']
                    or parts[2] not in tasks):
                continue
            files, rel = tasks[parts[2]], '/'.join(parts[3:])
            v.require(item.isfile() and not set(parts[3:]) & {'', '.', '..'} and rel not in files,
                      'invalid task member')
            files[rel] = source.extractfile(item).read()
    return tasks
