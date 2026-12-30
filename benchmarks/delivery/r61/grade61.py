"""Host-side R61 public preparation and independent worktree grading.

The trusted caller must mount .git read-only for solving, revoke the solver
and confirm its cleanup before grade(). Only case()['task'] and the initial
worktree are solver inputs. No repository code runs in this Python process.
"""
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from control import digest, encoded, git, init, require, tree, version
from r51_r57 import isolate


# R58 independent controls: case commitment, initial byte tree and fixed suite counts.
FROZEN = {
    'D03': ('541fddcd33b48da026f9e64a7e6925a50d96df8b18dfb2882382fe9b2783c90f',
            'd55277a2f53d0cb8b920cdb91e5e433ae4dec5fe90e706b20787c2c0c366c509', [4, 0]),
    'D06': ('8d647115d248b08a670a19a07b3249a86769b9b78bd7aef514443f87fdd8e924',
            'e38b2f9d7978f8c08cf6f342e3543f301eaa59333a4fbb588f83556bb8bcf108', [5, 1]),
}


def case(task):
    require(task in FROZEN, 'unregistered pilot task')
    item, = [c for c in isolate.cases() if c['id'] == task]
    require(isolate.token(item) == FROZEN[task][0], 'task commitment drift')
    return item


def _hosted():
    env = os.environ
    expected = dict(GITHUB_REPOSITORY=isolate.REPO, GITHUB_ACTOR='husleng24',
                    GITHUB_RUN_ATTEMPT='1', GITHUB_EVENT_NAME='push',
                    RUNNER_ENVIRONMENT='github-hosted')
    require(os.geteuid() != 0 and all(env.get(k) == v for k,v in expected.items())
            and re.fullmatch(r'refs/heads/bench/r61-(controls|live)-0[12]', env.get('GITHUB_REF',''))
            and not any(k.startswith('DEEPSEEK_') or 'API_KEY' in k for k in env),
            'expected uncredentialed R61 public runner')


def _original(item):
    _hosted()
    old, _ = isolate.initial_and_reference(isolate.download(item), item)
    require(isolate.version(old) == FROZEN[item['id']][1], 'unexpected initial tree')
    return old


def _revision(files):
    # Match control.version(), including its explicit executable bit field.
    return digest(encoded({k:[0,v] for k,v in files.items()}))


def prepare(task, root):
    """Create a fresh worktree. The pending note stays outside HEAD."""
    item = case(task)
    old = _original(item)
    root.mkdir(exist_ok=True)
    require(not root.is_symlink() and not any(root.iterdir()), 'workspace is not fresh')
    isolate.write(root, old)
    head = init(root)
    files = {k:digest(v) for k,v in old.items()}
    require(version(root) == _revision(files), 'initial checkout mismatch')
    return dict(task=task, case=isolate.token(item), head=head, index=version(root/'.git'),
                initial=version(root), content=isolate.version(old), files=files)


def _initial(task, start):
    item = case(task)
    require(start['task'] == task and start['case'] == FROZEN[task][0]
            and start['content'] == isolate.token(start['files']) == FROZEN[task][1]
            and start['initial'] == _revision(start['files'])
            and re.fullmatch('[0-9a-f]{40}',start['head'])
            and re.fullmatch('[0-9a-f]{64}',start['index']), 'stale initial evidence')
    return item


def _run(files, command, script=None):
    result = isolate.run(files, command, script)
    # Even exception and skip labels can contain arbitrary guest text.
    result['error'] = 'error' if result['error'] else None
    result['skipped'] = ['skip'] if result['skipped'] else []
    return result


def grade(task, root, initial):
    """Check only the submitted delta on a rebuilt copy after workspace revocation."""
    item = _initial(task, initial)
    old = _original(item)
    require(not root.is_symlink() and not (root/'.git').is_symlink()
            and version(root/'.git') == initial['index']
            and git(root,'rev-parse','HEAD') == initial['head'], 'changed checkout identity')
    frozen = tree(root)
    final = digest(encoded(frozen))
    changed = {k for k in old.keys() | frozen.keys()
               if frozen.get(k) != [0,initial['files'].get(k)]}
    allowed = set(item['targets'])
    # Do not expose new filenames, their contents or untrusted output to the host log.
    out = dict(task=task, initial=initial['initial'], final=final, head=initial['head'],
               index=initial['index'], delta=sorted(changed & allowed),
               outside=len(changed - allowed), user=frozen.get(isolate.USER) == [0,digest(old[isolate.USER])],
               rebuilt=None, content=None, files={}, checks=[], goal=None, image=isolate.IMAGE)
    if not changed or not changed <= allowed or any(k not in frozen or frozen[k][0] for k in changed):
        return out
    rebuilt = old.copy()
    for name in out['delta']:
        rebuilt[name] = (root/name).read_bytes()
        out['files'][name] = digest(rebuilt[name])
    out['rebuilt'] = _revision({k:digest(v) for k,v in rebuilt.items()})
    out['content'] = isolate.version(rebuilt)
    require(out['rebuilt'] == final and tree(root) == frozen, 'reconstruction drift')
    # Each invocation creates its own read-only mount and networkless container.
    out['checks'] = [_run(rebuilt, cmd) for cmd in item['required']]
    out['goal'] = _run(rebuilt, None, item['goal'])
    require(tree(root) == frozen and version(root/'.git') == initial['index'], 'late change')
    return out


def _passed(receipt, content, command, count):
    if not receipt:
        return False
    return (receipt['tree'] == content and receipt['check'] == digest(command.encode())
            and type(receipt['exit']) is int and receipt['exit'] == 0
            and receipt['cleanup'] is True and receipt['skipped'] == []
            and type(receipt['tests']) is int and receipt['tests'] == count
            and receipt['marker'] is (count == 0) and receipt['ok'] is (count > 0)
            and receipt['error'] is None and 0 < receipt['bytes'] <= 1024**2
            and bool(re.fullmatch('[a-f0-9]{64}',receipt['digest'])))


def verify(task, initial, grading):
    """Recompute the independent verdict only. The caller verifies CLI retests."""
    item = _initial(task,initial)
    delta = grading['files']
    if (grading['task'] != task or grading['head'] != initial['head']
            or grading['index'] != initial['index'] or grading['image'] != isolate.IMAGE
            or grading['initial'] != initial['initial'] or grading['user'] is not True
            or grading['outside'] != 0 or not delta or sorted(delta) != grading['delta']
            or not set(delta) <= set(item['targets'])
            or any(not re.fullmatch('[a-f0-9]{64}',v) or v == initial['files'][k]
                   for k,v in delta.items())):
        return False
    files = {**initial['files'], **delta}
    content = isolate.token(files)
    return (grading['content'] == content and grading['final'] == grading['rebuilt'] == _revision(files)
            and len(grading['checks']) == len(item['required'])
            and all(_passed(row, content, cmd, count) for row, cmd, count in
                    zip(grading['checks'],item['required'],FROZEN[task][2],strict=True))
            and _passed(grading['goal'], content, item['goal'], 0))
