"""Build a disposable, history-free Git view for a trusted check supervisor."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time


def environment(container_root):
    """Settings for the isolated command only. Mount the entire copy read-only."""
    if not os.path.isabs(container_root) or '*' in str(container_root):
        raise ValueError('expected the exact absolute check root')
    return dict(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null',
                GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='safe.directory',
                GIT_CONFIG_VALUE_0=str(container_root), GIT_OPTIONAL_LOCKS='0')


def _validate(files):
    if len(files) > 4096:
        raise ValueError('too many Git inputs')
    size = 0
    for name, body in files.items():
        if (not isinstance(name, str) or not name.isprintable() or '\\' in name
                or any(p.lower() in ('', '.', '..', '.git') for p in name.split('/'))
                or len(name.encode()) > 4095 or not isinstance(body, bytes)):
            raise ValueError('invalid Git input')
        size += len(body)
        if size > 32 << 20:
            raise ValueError('Git input too large')


def prepare(root, base, initial):
    """Add only .git to a fresh, exclusively owned disposable directory.

    base and initial are independently approved mappings of relative names to
    bytes for regular, non-executable files. Both will be visible to the check.
    Never pass an original checkout or derive either mapping from current files.
    Discard the entire copy on error. The caller owns the outer time limit,
    read-only mount, isolation, version checks and teardown.
    """
    _validate(base)
    _validate(initial)
    root = Path(root)
    if root.is_symlink() or not root.is_dir() or os.path.lexists(root/'.git'):
        raise ValueError('expected a fresh check copy')

    # Build outside the project. Git sees no project attributes, configs,
    # alternate objects, hooks, repository discovery or credential helpers.
    env = dict(PATH='/usr/bin:/bin', HOME='/nonexistent', LC_ALL='C',
               GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null')
    for role in ('AUTHOR', 'COMMITTER'):
        env.update({f'GIT_{role}_NAME': 'Workspace', f'GIT_{role}_EMAIL': 'local@invalid',
                    f'GIT_{role}_DATE': '2000-01-01T00:00:00Z'})
    deadline = time.monotonic() + 10
    with TemporaryDirectory(dir=root.parent) as tmp:
        work = Path(tmp)

        def git(*args, data=b''):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('Git view preparation timed out')
            return subprocess.run(['/usr/bin/git', *args], cwd=work, env=env, input=data,
                                  stdout=subprocess.PIPE, timeout=remaining, check=True).stdout

        git('init', '-q', '--template=', '--initial-branch=main')
        # Numeric spool names keep user paths out of the line-oriented input.
        # Hash each distinct byte string once, without clean filters.
        ids = dict.fromkeys([*base.values(), *initial.values()])
        if ids:
            for i, body in enumerate(ids):
                (work/str(i)).write_bytes(body)
            names = b''.join(f'{i}\n'.encode() for i in range(len(ids)))
            hashes = git('hash-object', '-w', '--no-filters', '--stdin-paths', data=names)
            ids = dict(zip(ids, hashes.splitlines(), strict=True))

        def index(files):
            entries = b''.join(b'100644 ' + ids[data] + b'\t' + name.encode() + b'\0'
                               for name, data in sorted(files.items()))
            git('update-index', '-z', '--index-info', data=entries)
            if git('ls-files', '-z', '--stage') != entries.replace(b'\t', b' 0\t'):
                raise ValueError('incomplete Git index')

        index(base)
        tree = git('write-tree').strip()
        commit = git('commit-tree', tree, '-m', 'Original workspace').strip()
        git('update-ref', 'HEAD', commit)
        git('read-tree', '--empty')
        index(initial)
        # Never normalize the byte snapshots through project-supplied attributes.
        info = work/'.git/info'
        info.mkdir(exist_ok=True)
        (info/'attributes').write_text('* -text -ident -filter !working-tree-encoding\n')
        (work/'.git').rename(root/'.git')
