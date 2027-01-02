"""Host-only inventory and independent Git reconstruction for isolated tasks."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import select as io
import stat
import subprocess
import tempfile
import time


# Names and contents must fit the repository full-build contract.
NAME = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*){0,11}')
FILES, VERSION, TEXT, DEPENDENCY = 1024, 16 << 20, 256 << 10, 1 << 20
RECONSTRUCT_SECONDS = 30
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _git(root, *args):
    # Only query metadata in the checkout. All diffs and applications run
    # in fresh directories outside it, with no project filters or config.
    env = dict(PATH='/usr/bin:/bin', HOME='/nonexistent', LC_ALL='C',
               GIT_CEILING_DIRECTORIES=str(root.parent), GIT_OPTIONAL_LOCKS='0',
               GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null', GIT_ATTR_NOSYSTEM='1',
               GIT_NO_LAZY_FETCH='1', GIT_ALLOW_PROTOCOL='')
    argv = ['/usr/bin/git', '--no-pager', '--literal-pathspecs', '-c', 'core.fsmonitor=false',
            '-c', 'core.hooksPath=/dev/null', *args]
    return dict(args=argv, cwd=root, env=env, stderr=subprocess.DEVNULL)


def _git_output(root, *args, limit, deadline):
    data = bytearray()
    with subprocess.Popen(**_git(root, *args), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE) as proc:
        try:
            while True:
                left = deadline - time.monotonic()
                if left <= 0 or not io.select([proc.stdout], [], [], left)[0]:
                    raise ValueError('Git ' + args[0] + ' timed out')
                part = os.read(proc.stdout.fileno(), 65536)
                if not part:
                    break
                data.extend(part)
                if len(data) > limit:
                    if args[0] == 'diff':
                        raise ValueError('Historical patch exceeds 256 KiB')
                    raise ValueError('Git inventory exceeds 1 MiB, select fewer paths')
            return proc.wait(timeout=max(0, deadline - time.monotonic())), bytes(data)
        except subprocess.TimeoutExpired as exc:
            raise ValueError('Git ' + args[0] + ' timed out') from exc
        finally:
            if proc.poll() is None:
                proc.kill()


def _metadata(root, *args):
    # Two bounded records per path (index and HEAD), with extra room to
    # identify excluded/deleted inputs and diagnose oversized selections.
    rc, data = _git_output(root, *args, limit=1 << 20, deadline=time.monotonic() + 15)
    if rc == 1 and args[0] == 'rev-parse' and '--verify' in args:
        return b''  # An unborn branch has an index but no HEAD yet.
    if rc:
        raise ValueError('Cannot read Git repository via ' + args[0])
    return data


def _tracked(root, scopes):
    if _metadata(root, 'rev-parse', '--show-toplevel') != os.fsencode(root) + b'\n':
        raise ValueError('Workspace must be a Git worktree root')
    index, head = {}, {}
    for record in _metadata(root, 'ls-files', '--stage', '-z', '--', *scopes).split(b'\0'):
        if record:
            entry, name = record.split(b'\t', 1)
            mode, oid, stage = entry.split()
            if stage != b'0':
                raise ValueError('Unmerged Git input ' + os.fsdecode(name))
            index[os.fsdecode(name)] = (mode, oid)
    if _metadata(root, 'rev-parse', '--verify', '-q', 'HEAD'):
        for record in _metadata(root, 'ls-tree', '-rz', 'HEAD', '--', *scopes).split(b'\0'):
            if record:
                entry, name = record.split(b'\t', 1)
                mode, _, oid = entry.split()
                head[os.fsdecode(name)] = (mode, oid)
    return index, head


def _valid(name):
    return isinstance(name, str) and len(name) < 256 and NAME.fullmatch(name)


def _read(root, name, *, vacant=False):
    """Read one bounded regular file, or require absence including case aliases."""
    fd = os.open(root, DIRECTORY)
    parts = name.split('/')
    try:
        for i, part in enumerate(parts):
            if vacant:
                with os.scandir(fd) as entries:
                    for entry in entries:
                        if entry.name.lower() == part.lower() and entry.name != part:
                            raise ValueError('Case conflict ' + name)
            if i < len(parts) - 1:
                child = os.open(part, DIRECTORY, dir_fd=fd)
                os.close(fd)
                fd = child
        info = os.stat(part, dir_fd=fd, follow_symlinks=False)
        if vacant:
            raise ValueError('New path already exists ' + name)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('Expected a single-link regular file ' + name)
        with os.fdopen(os.open(part, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd), 'rb') as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise ValueError('Input changed ' + name)
            data = stream.read(DEPENDENCY + 1)
        if len(data) > DEPENDENCY:
            raise ValueError('File exceeds 1 MiB ' + name)
        return data, bool(info.st_mode & stat.S_IXUSR)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ValueError('Inaccessible or linked path ' + name) from exc
    finally:
        os.close(fd)


def _editable(data):
    if len(data) > TEXT or b'\0' in data:
        return False
    try:
        data.decode('utf-8')
        return True
    except UnicodeDecodeError:
        return False


def _input_selection(files, selectors, added):
    """Describe the outermost selectors represented in the captured files."""
    directories, individual = set(), []
    untracked = set(added)
    for name, _ in files:
        if name in untracked:
            continue
        for parent in reversed(Path(name).parents):
            if str(parent) in selectors:
                directories.add(str(parent))
                break
        else:
            individual.append(name)
    return dict(tracked_directories=sorted(directories), tracked_files=individual, added_files=added)


def select(host, root: Path, paths: list[str], additions: list[str], target=None):
    """Return the manifest, local differences and the exact captured inputs.

    Literal paths restrict tracked inputs. Root instructions always accompany
    them. Only exact filenames explicitly added can supply untracked bytes.
    Each Git comparison and upload use the same stable file read. The host
    rechecks these bytes and identities independently before publication.
    """
    paths = [p.rstrip('/') for p in paths]
    all_paths = not paths or '.' in paths
    paths = [p for p in paths if p != '.']
    if any(not _valid(p) for p in paths + additions):
        raise ValueError('Expected a supported relative file or directory name')
    scopes = [] if all_paths else sorted(set(paths + additions + ['AGENTS.md']))
    index, head = _tracked(root, scopes)
    names = set(index) | set(head)
    for path in paths:
        if not any(n == path or n.startswith(path + '/') for n in names):
            raise ValueError('No tracked files at ' + path)
    if len(set(additions)) != len(additions) or set(additions).intersection(index):
        raise ValueError('Add each untracked file only once')
    excluded = sorted(n for n in names if not _valid(n))
    selected = (names - set(excluded)) | set(additions)
    files, seen, identities, contents = [], set(), [], []
    info = dict(excluded=excluded, dirty=[], deleted=[], added=sorted(additions),
                dependencies=[], executables=[], bytes=0)
    for name in sorted(selected):
        if name not in additions and name not in index:
            info['deleted'].append(name)
            continue
        try:
            item = host.regular(root, name, DEPENDENCY, missing_ok=True)
        except (OSError, host.Stopped) as exc:
            raise ValueError(f'Cannot read {name} (limit 1 MiB): {exc}') from exc
        if item is None:
            if name in additions:
                raise ValueError('Missing untracked file ' + name)
            info['deleted'].append(name)
            continue
        if len(files) == FILES:
            raise ValueError('Selected inputs exceed the 1024 path limit, select fewer paths')
        if name.lower() in seen:
            raise ValueError('Duplicate input path ' + name)
        seen.add(name.lower())
        stamp, data = item
        executable = bool(stamp.mode & stat.S_IXUSR)
        info['bytes'] += len(data)
        if info['bytes'] > VERSION:
            raise ValueError('Selected inputs exceed 16 MiB, select fewer paths')
        if name in index:
            mode, oid = index[name]
            if mode not in (b'100644', b'100755'):
                raise ValueError('Unsupported Git mode ' + name)
            blob = b'blob %d\0' % len(data) + data
            current = hashlib.new('sha256' if len(oid) == 64 else 'sha1', blob).hexdigest().encode()
            if index[name] != head.get(name) or current != oid or executable != (mode == b'100755'):
                info['dirty'].append(name)
        if executable:
            info['executables'].append(name)
        editable = _editable(data)
        if not editable:
            info['dependencies'].append(name)
        files.append([name, editable])
        identities.append(stamp)
        contents.append(base64.b64encode(data).decode('ascii'))
    if not files:
        raise ValueError('No supported files in selection')
    info['input_selection'] = _input_selection(files, {'.'} if all_paths else set(paths), info['added'])
    return files, info, host.versions(root, target, identities), contents


def _rebuilt(root, initial, editable):
    """Derive operations from the reconstructed tree, independently of the offer."""
    after = {}
    size = 0

    def visit(folder):
        nonlocal size
        with os.scandir(folder) as entries:
            for entry in entries:
                path = Path(entry.path)
                name = str(path.relative_to(root))
                if not _valid(name):
                    raise ValueError('Unsupported path in patch')
                if entry.is_dir(follow_symlinks=False):
                    visit(path)
                    continue
                data, executable = _read(root, name)
                size += len(data)
                if executable or len(after) >= FILES or size > VERSION:
                    raise ValueError('Reconstructed tree exceeds repository contract')
                after[name] = hashlib.sha256(data).hexdigest()
                if after[name] != initial.get(name) and not _editable(data):
                    raise ValueError('Non-text change ' + name)

    visit(root)
    changed = set()
    for name in initial.keys() | after.keys():
        if initial.get(name) != after.get(name):
            if name in initial and name not in editable:
                raise ValueError('Read-only dependency changed ' + name)
            changed.add((name if name in initial else None, name if name in after else None))
    return after, changed


def verify(root, spec, contents, patch: bytes, operations, digest, *, deadline=None):
    """Apply the reviewed bytes only in a fresh copy. Raise ValueError on mismatch.

    The caller separately checks the identities and bytes of all original
    inputs at publication. New paths require a vacancy check on the host too.
    """
    if (not patch or not _editable(patch) or b'\nGIT binary patch\n' in patch
            or not 0 < len(spec['files']) == len(contents) <= FILES):
        raise ValueError('Unsupported patch or input snapshot')
    initial, editable = {}, set()
    with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
        copy = Path(tmp).resolve()
        for (name, writable), raw in zip(spec['files'], contents):
            if not _valid(name):
                raise ValueError('Invalid source path')
            path = copy / name
            path.parent.mkdir(parents=True, exist_ok=True)
            data = base64.b64decode(raw, validate=True)
            with path.open('xb') as stream:
                stream.write(data)
            initial[name] = hashlib.sha256(data).hexdigest()
            if writable:
                editable.add(name)
        remaining = RECONSTRUCT_SECONDS if deadline is None else deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError('Git reconstruction timed out')
        result = subprocess.run(**_git(copy, 'apply', '--no-index', '--whitespace=nowarn', '-p1', '-'),
                                input=patch, stdout=subprocess.DEVNULL, timeout=remaining)
        if result.returncode:
            raise ValueError('Git cannot reconstruct the patch from the selected inputs')
        after, changed = _rebuilt(copy, initial, editable)
    encoded = json.dumps(after, sort_keys=True, separators=(',', ':')).encode('ascii')
    if hashlib.sha256(encoded).hexdigest() != digest:
        raise ValueError('Reconstructed tree differs from the frozen candidate')
    if (not changed or not isinstance(operations, list) or len(operations) != len(changed)
            or not all(isinstance(pair, list) and len(pair) == 2 and
                       all(n is None or _valid(n) for n in pair) for pair in operations)
            or {tuple(pair) for pair in operations} != changed):
        raise ValueError('Reported operations differ from the reconstructed changes')
    for name in after.keys() - initial.keys():
        _read(root, name, vacant=True)


def _check_paths(names):
    """Check the union, including deleted paths, as the repository does."""
    if len(names) > FILES or not all(_valid(name) for name in names):
        raise ValueError('Invalid historical paths')
    # Reject aliases before creating either side on a case-folding host.
    leaves = {name.lower() for name in names}
    if len(leaves) != len(names):
        raise ValueError('Duplicate historical path')
    folders = {}
    for name in names:
        for folder in map(str, Path(name).parents):
            key = folder.lower()
            if key in leaves or folders.setdefault(key, folder) != folder:
                raise ValueError('Conflicting historical paths')


def previous_patch(root, spec, contents, delta, digest):
    """Render an earlier observed tree from captured inputs and a complete delta.

    Only return a patch after reconstructing the exact revision independently.
    This does not check the source for drift, run a verifier or permit export.
    """
    files = spec['files']
    if (not isinstance(delta, dict) or not 0 < len(delta) <= FILES or
            not 0 < len(files) == len(contents) <= FILES):
        raise ValueError('Invalid historical changes or inputs')
    sources = dict(files)
    _check_paths(sources.keys() | delta.keys())
    # A historical diff and its independent application share the one
    # reconstruction interval reserved by the task controller.
    deadline = time.monotonic() + RECONSTRUCT_SECONDS
    operations = []
    remaining = TEXT
    try:
        with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
            copy = Path(tmp).resolve()
            a, b = copy / 'a', copy / 'b'
            a.mkdir()
            b.mkdir()
            for (name, writable), raw in zip(files, contents):
                if name not in delta:
                    continue
                if not writable:
                    raise ValueError('Read-only dependency changed ' + name)
                (a / name).parent.mkdir(parents=True, exist_ok=True)
                (a / name).write_bytes(base64.b64decode(raw, validate=True))
            for name, raw in delta.items():
                if raw is None and name not in sources:
                    raise ValueError('Unknown deleted file ' + name)
                operations.append([name if name in sources else None, name if raw is not None else None])
                if raw is None:
                    continue
                if not isinstance(raw, str) or len(raw) > 4 * ((remaining + 2) // 3):
                    raise ValueError('Invalid or oversized historical content')
                data = base64.b64decode(raw, validate=True)
                remaining -= len(data)
                if remaining < 0 or not _editable(data) or base64.b64encode(data).decode('ascii') != raw:
                    raise ValueError('Invalid or oversized historical content')
                (b / name).parent.mkdir(parents=True, exist_ok=True)
                (b / name).write_bytes(data)
            rc, patch = _git_output(copy, 'diff', '--no-index', '--no-ext-diff', '--no-textconv',
                                    '--no-prefix', '--no-renames', '--', 'a', 'b', limit=TEXT, deadline=deadline)
            if rc != 1:  # Git diff --no-index returns 1 for differences.
                raise ValueError('Cannot generate historical patch')
        verify(root, spec, contents, patch, operations, digest, deadline=deadline)
        return patch
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError('Cannot reconstruct historical patch') from exc
