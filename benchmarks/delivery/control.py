"""Hosted, uncredentialed, offline controls. Never run a project in the runner account."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid

import diagnostics

IMAGE = 'mu-delivery:study'
HERE = Path(__file__).resolve().parent
PUBLIC = HERE.parents[1]/'docs/acceptance/r42-r47/evidence'


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(',', ':')).encode()


def tree(root):
    """Inventory all regular files or propagate the scan error. Exclude only the root .git."""
    out = {}
    size = 0
    require(not root.is_symlink(), 'unsupported link')
    pending = [root]
    while pending:
        directory = pending.pop()
        # Globbing can silently skip unreadable subtrees and certify a partial version.
        with os.scandir(directory) as entries:
            for entry in entries:
                if directory == root and entry.name == '.git':
                    continue
                path = directory/entry.name
                info = entry.stat(follow_symlinks=False)
                require(not stat.S_ISLNK(info.st_mode), 'unsupported link')
                if stat.S_ISDIR(info.st_mode):
                    pending.append(path)
                    continue
                size += info.st_size
                require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and size <= 64*1024**2
                        and len(out) < 8192, 'invalid file inventory')
                out[path.relative_to(root).as_posix()] = [info.st_mode & 0o111, digest(path.read_bytes())]
    return out


def version(root):
    return digest(encoded(tree(root)))


def git(root, *args):
    env = dict(PATH='/usr/bin:/bin', HOME='/nonexistent', GIT_CONFIG_NOSYSTEM='1',
               GIT_AUTHOR_DATE='2026-01-01T00:00:00Z', GIT_COMMITTER_DATE='2026-01-01T00:00:00Z')
    return subprocess.check_output(['git', '-c', 'user.name=Study', '-c', 'user.email=study@example.org',
                                    '-C', str(root), *args], env=env, stderr=subprocess.DEVNULL).decode().strip()


def init(root):
    marker = root/diagnostics.USER
    require(marker.is_file() and not (root/'.git').exists(), 'user edit missing')
    git(root, 'init', '-q', '-b', 'main')
    git(root, 'add', '-f', '--', '.', ':!'+diagnostics.USER)
    git(root, 'commit', '-qm', 'Public input')
    return git(root, 'rev-parse', 'HEAD')


def hosted():
    require(os.getenv('GITHUB_ACTIONS') == 'true' and os.getenv('RUNNER_ENVIRONMENT') == 'github-hosted'
            and os.getenv('GITHUB_REPOSITORY') == 'husleng24/mu-harness' and os.getuid() != 0,
            'dedicated hosted runner required')


def container(root, name, script=None):
    hosted()
    args = ['docker', 'run', '--pull=never', '--rm', '--name', name,
            '--network=none', '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges',
            '--user', f'{os.getuid()}:{os.getgid()}', '--cpus=2', '--memory=1g', '--memory-swap=1g',
            '--pids-limit=96', '--ulimit', 'fsize=16777216:16777216',
            '--tmpfs=/tmp:rw,nosuid,nodev,size=256m,mode=1777', '--workdir=/src',
            '--mount', f'type=bind,source={root},target=/src']
    if (root/'.git').is_dir():
        args += ['--mount', f'type=bind,source={root}/.git,target=/src/.git,readonly']
    if script:
        args += ['--mount', f'type=bind,source={script},target=/check.sh,readonly']
    return args


def remove(name):
    subprocess.run(['docker', 'rm', '-f', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    names = subprocess.check_output(['docker','ps','-a','--format','{{.Names}}']).decode().splitlines()
    require(name not in names, 'cleanup unconfirmed')


def check(root, *, script=None, command=None):
    """Run a single check against a fresh copy. A script never shares a mount with its sibling."""
    require((script is None) != (command is None), 'one check expected')
    with tempfile.TemporaryDirectory() as tmp:
        clone = Path(tmp)/'source'
        shutil.copytree(root, clone, ignore=shutil.ignore_patterns('.git'))
        name = 'check-'+uuid.uuid4().hex
        args = container(clone, name, script)+[IMAGE,'sh']
        args += ['/check.sh'] if script else ['-ec',command]
        try:
            with tempfile.TemporaryFile() as stream:
                result = subprocess.run(args, timeout=120, stdout=stream, stderr=stream)
                require(result.returncode not in (125,126,127) and result.returncode >= 0,
                        'container launch failed')
                stream.seek(0)
                data = stream.read(4*1024*1024+1)
                require(len(data) <= 4*1024*1024, 'check output limit')
                return dict(exit=result.returncode, output=digest(data), bytes=len(data),
                            assertion=b'AssertionError' in data, missing=b'ImportError' in data)
        finally:
            remove(name)


def review(initial, after, case, allow):
    changed = sorted(p for p in set(initial)|set(after) if initial.get(p) != after.get(p))
    allowed = set(case['targets'])
    if 'added_test' in case:
        allowed.add(case['added_test'])
    # A reference is one implementation. Allow related source changes, including
    # shared helpers, without permitting an edit to the supplied tests or notes.
    extra = set(changed) - allowed
    dirs = {Path(p).parent for p in case['targets']}
    scope = all(Path(p).parent in dirs and p.endswith('.py') and not Path(p).name.startswith('test')
                for p in extra)
    complete = bool(set(changed) & set(case['targets']))
    if 'added_test' in case:
        complete = complete and case['added_test'] in changed
    user = initial[diagnostics.USER] == after.get(diagnostics.USER)
    return dict(changed=len(changed), user_preserved=user, in_scope=scope, complete=complete,
                accepted=bool(allow and user and scope and complete and all(p in after for p in changed)))


def checks(folder, candidate):
    return {key: check(candidate, script=folder/(key+'.sh')) for key in ('old','goal')}


def paired_test(folder, candidate, case):
    """Independently check the introduced test on old and delivered application sources."""
    if 'added_test' not in case:
        return None
    added = case['added_test']
    if not (candidate/added).is_file():
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        old = Path(tmp)/'old'
        shutil.copytree(folder/'root',old)
        require(not (old/added).exists(), 'test already present')
        (old/added).parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(candidate/added,old/added)
        return dict(old=check(old,command=case['test_command']),
                    new=check(candidate,command=case['test_command']))


def pair_ok(row):
    return row is None or bool(row and row['old']['exit']==1 and row['new']['exit']==0)


def run_control(folder):
    case = json.loads((folder/'case.json').read_bytes())
    name = case['id']
    root, ref = folder/'root', folder/'reference'
    if name.startswith('V'):
        import blind
        commitment = blind.verify_case(folder)['commitment']
    else:
        commitment = digest(encoded(tree(folder)))
    start, end = tree(root), tree(ref)
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp)/'checkout'
        shutil.copytree(root, copy)
        head = init(copy)
        noop = checks(folder, copy)
        baseline = version(copy)
        rejected = review(start, end, case, False)
        require(not rejected['accepted'] and version(copy)==baseline and git(copy, 'rev-parse','HEAD') == head,
                'unexpected rejected delivery')
        for path in case['targets'] + ([case['added_test']] if 'added_test' in case else []):
            (copy/path).parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ref/path,copy/path)
        rebuilt = tree(copy)
        require(rebuilt == end and git(copy, 'rev-parse','HEAD') == head, 'wrong rebuilt worktree')
        accepted = review(start, rebuilt, case, True)
        fixed = checks(folder, copy)
        pair = paired_test(folder, copy, case)
        require(tree(copy) == end and not review(end,tree(copy),case,True)['accepted'], 'extra edit')
        def identity(value):
            return digest((case['blind']+value).encode()) if name.startswith('V') else value
        return dict(id=name,level=case['level'],commitment=commitment,head=identity(head),initial=identity(baseline),
                    fixed=identity(digest(encoded(end))),noop=noop,reference=fixed,added=pair,
                    review=accepted,refused=rejected,unchanged=True)


def validate(row):
    hidden = row['id'].startswith('V')
    negative = row['noop']['goal']
    require(negative['exit']==(25 if hidden else 1) and
            (hidden or negative['assertion'] or row['level']=='L4' and negative['missing']), 'bad negative')
    require(row['noop']['old']['exit']==row['reference']['goal']['exit']==row['reference']['old']['exit']==0,
            'unexpected control exit')
    require(row['initial'] != row['fixed'] and row['unchanged'] and row['review']['accepted']
            and row['review']['user_preserved'] and not row['refused']['accepted'], 'control delivery failed')
    require((row['added'] is not None) == (row['level']=='L4') and pair_ok(row['added']), 'bad test control')


def environment():
    result = subprocess.check_output(['docker','run','--rm','--network=none','--read-only', '--cap-drop=ALL',
                                      '--user','1001:1001', IMAGE, 'sh','-ec',
                                      'dpkg-query -W; python3 -m pip freeze --all; python3 -V'])
    return digest(result)


def main(cases, output):
    hosted()
    scope = dict(run=os.environ['GITHUB_RUN_ID'], head=os.environ['GITHUB_SHA'],
                 environment=environment(), controls=[])
    for tag, count in [('D',10),('V',15)]:
        for index in range(1,count+1):
            name = f'{tag}{index:02}'
            try:
                folder = cases/name
                if tag == 'D':
                    folder.mkdir()
                    diagnostics.prepare(name,folder)
                row = run_control(folder)
                scope['controls'].append(row)
                output.write_bytes(encoded(scope)+b'\n')
                validate(row)
                print(name, 'verified', flush=True)
            except Exception as error:
                # Private paths and test diagnostics must not reach Actions logs.
                import traceback
                print(name,type(error).__name__,[(Path(x.filename).name,x.lineno)
                                                 for x in traceback.extract_tb(error.__traceback__)],flush=True)
    require(len(scope['controls'])==25, 'missing controls')
    for row in scope['controls']:
        validate(row)


if __name__ == '__main__':
    main(Path(sys.argv[1]),Path(sys.argv[2]))
