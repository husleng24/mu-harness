import io
from pathlib import Path
import re
import sys
import tarfile
import tomllib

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


def repository(url):
    return v.label(url).strip().lower().rstrip('/').removeprefix('https://').removesuffix('.git')


def describe(name, files):
    """Check one task from the pinned archive without importing the sealed assignment."""
    spec = tomllib.loads(files['task.toml'].decode())
    meta, verifier = spec['metadata'], spec['verifier']
    repo = repository(meta['repository_url'])
    image = spec['environment']['docker_image']
    v.require(spec['task']['name'] == 'datacurve/'+name, 'task source drift')
    base = meta['base_commit_hash']
    config = v.parse(files['tests/config.json'])
    v.require(config['base_commit'] == base and re.fullmatch('[a-f0-9]{7,40}', base), 'wrong baseline')
    collect, = verifier['collect']
    v.require(collect['command'] == 'cd /app && mkdir -p /logs/artifacts && git config --global '
              '--add safe.directory /app && git diff --binary '+base+' HEAD > /logs/artifacts/model.patch',
              'unsupported delivery')
    totals = {}
    for group in ('f2p', 'p2p'):
        key = group+'_total'
        nodes = config[group+'_node_ids']
        v.require(type(nodes) is list and nodes, 'test count drift')
        totals[key] = len(nodes)
    tests = {p: v.sha(raw) for p, raw in files.items() if p.startswith('tests/')}
    row = dict(id=name, delivery='commit',
               origin=repo, checksum=checksum(files), **totals, start_sha256=v.object_digest(base),
               prompt_sha256=v.sha(files['instruction.md']),
               verifier_sha256=v.object_digest([v.object_digest(verifier), tests]))
    return dict(row=row, image=image, base=base, upstream=meta.get('category'))
