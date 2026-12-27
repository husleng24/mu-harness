"""Prepare only public immutable inputs before any guest, TLS identity or model request."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import stat
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/'goal')]
import runner_inputs
import runner_workspace as workspace
from runner_workspace import v

# Only public D entries from the original, digest-checked acquisition index.
MANIFESTS = {
    'httpx-streaming-json-iteration': '47d0af14d988caa7d22b14312be2c3ee4e9ac799a5679bd83d19f298d346749d',
    'tengo-destructuring-bindings': '4ef42ab32e07164ff16f4af59da104016a605cf436c6fde1be8c68745740582f',
    'eicrud-keyset-pagination-cursor': 'e4256a45acc84af565c5981b94ec1375870d87b65370c000216c7653291ea6bd',
}


def boot_files():
    files = {}
    for part, source, count in [('inputs', 'alpine.lock', 10), ('extra', 'work.lock', 8)]:
        rows = (workspace.fetch.ALPINE_LOCK.parent/source).read_text().splitlines()
        v.require(len(rows) == count, 'unexpected boot lock')
        for line in rows:
            digest, name = line.split()
            v.require(Path(name).name == name and name not in ('.', '..'), 'unexpected boot name')
            files[part+'/'+name] = digest
    return files


def _folder(path):
    info = path.lstat()
    v.require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid(), 'unexpected cache directory')


def _inventory(path, files):
    """Accept the exact original regular files. No additional archive or writable state."""
    expected = set(files)
    expected.update(str(p) for key in files for p in Path(key).parents if str(p) != '.')
    pending = [path]
    while pending:
        folder = pending.pop()
        _folder(folder)
        for child in folder.iterdir():
            key = str(child.relative_to(path))
            v.require(key in expected, 'unexpected cache member')
            expected.remove(key)
            if key not in files:
                pending.append(child)
                continue
            info = child.lstat()
            v.require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid(),
                      'invalid cache file')
            digest, size = files[key]
            v.require(info.st_size == size if size is not None else 0 < info.st_size <= 134217728,
                      'wrong cache length')
            if digest is not None:
                with child.open('rb') as stream:
                    v.require(hashlib.file_digest(stream, 'sha256').hexdigest() == digest, 'cache digest mismatch')
    v.require(not expected, 'incomplete cache')


def _tools(path):
    files = {'client/'+name: (digest, size) for name, (_, digest, size) in runner_inputs.plan().items()}
    files.update({'boot/'+name: (digest, None) for name, digest in boot_files().items()})
    _inventory(path, files)


def _disk(path, spec, task):
    name, disk = spec['id'], spec['disk']
    descriptors = 'commit-grader/'+name+'-'
    _inventory(path, {'input.disk': (None, disk['bytes']),
                      descriptors+'config.json': (disk['config_sha256'], None),
                      descriptors+'manifest.json': (MANIFESTS[name], None)})
    workspace.check_disk(path/'input.disk', disk)
    metadata, _ = workspace.images.catalog(path/'commit-grader', {name: task})
    v.require(metadata[name]['architecture'] == 'amd64', 'invalid cache architecture')


def _selection(root, slot):
    v.require(slot in ('D1', 'D2', 'D3'), 'only public diagnostics may be cached')
    _folder(root)
    spec = workspace.diagnostic(slot)
    _, _, task = workspace.source(spec)
    return spec, task


def prepare_tools(root):
    """Fill or verify shared client and boot inputs without selecting any task."""
    _folder(root)
    path = root/'tools'
    if not os.path.lexists(path):
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            stage = Path(tmp)
            (stage/'client').mkdir(mode=0o700)
            (stage/'boot').mkdir(mode=0o700)
            runner_inputs.prepare(stage/'client')
            workspace.prepare_boot(stage/'boot')
            _tools(stage)
            stage.rename(path)
    else:
        _tools(path)


def prepare(root, slot):
    """One pre-guest fill. A partial or invalid restore is never silently replaced."""
    spec, task = _selection(root, slot)

    def disk():
        path = root/slot
        if not os.path.lexists(path):
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                stage = Path(tmp)
                workspace.prepare_disk(stage, spec, task)
                _disk(stage, spec, task)
                stage.rename(path)
        else:
            _disk(path, spec, task)

    with ThreadPoolExecutor(max_workers=2) as pool:
        preparation = pool.submit(prepare_tools, root)
        disk()
        preparation.result()


def _move(path, target):
    dest = target/path.name
    v.require(not os.path.lexists(dest), 'occupied run directory')
    path.rename(dest)


def consume_tools(root, project, *, client=None):
    """Recheck the entire tools cache. Grading alone needs only the Alpine inputs."""
    _folder(root)
    _tools(root/'tools')
    boot = root/'tools/boot'
    _move(boot/'inputs', project)
    if client is not None:
        _move(boot/'extra', project)
        for path in (root/'tools/client').iterdir():
            _move(path, client)


def consume(root, client, project, slot):
    """Move verified inputs into a fresh run after the last cache save step."""
    spec, task = _selection(root, slot)
    _disk(root/slot, spec, task)
    consume_tools(root, project, client=client)
    for path in (root/slot).iterdir():
        _move(path, project)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('slot', choices=(*workspace.SLOTS, 'tools'))
    args = parser.parse_args()
    try:
        args.folder.mkdir(mode=0o700, exist_ok=True)
        if args.slot == 'tools':
            prepare_tools(args.folder)
        else:
            prepare(args.folder, args.slot)
    except Exception as error:
        sys.exit('Public input preparation stopped '+type(error).__name__)
