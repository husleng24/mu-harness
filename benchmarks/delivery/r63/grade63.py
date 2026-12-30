"""Independent R63 grading on the trusted host.

Only the public task string and the initial worktree may enter the solver.
Keep .git read-only and revoke the solver before grading. Each check sees
only a new read-only copy of the reconstructed files in its own guest.
"""
import os
from pathlib import Path
import platform
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from control import digest, encoded, git, init, require, tree, version
from r51_r57 import isolate
from r61.grade61 import _passed, _revision, _run


# Bound to R58 isolation.json by test_grade63. A count of zero requires a
# completed script with the end marker rather than a unittest summary.
FROZEN = {
    'D05': ('f9d1575f73087d607999cc270d4666703398ed44954a35b00bec20b236893c98',
            '2da9a046dce5a80d71649da38d3c8e473f4d7413fb6db12f1e3b82edcc400ab5', [4, 4, 0]),
    'D04': ('13ac34f0c4f5be2e27cef9999824b59164e8071bfdaf20f7603b0903fd084585',
            'b0136537c362ed4942495bd121838b3902b1992faea4a180996334b6b429b6fc', [1, 1]),
}
_RECEIPT = {'bytes', 'check', 'cleanup', 'digest', 'error', 'exit', 'marker', 'ok', 'skipped', 'tests', 'tree'}


def case(task):
    """Return trusted evaluator metadata, including private checks."""
    require(task in FROZEN, 'unregistered R63 task')
    item, = [c for c in isolate.cases() if c['id'] == task]
    require(isolate.token(item) == FROZEN[task][0], 'unexpected task definition')
    return item


def _hosted():
    expected = dict(GITHUB_ACTIONS='true', GITHUB_REPOSITORY=isolate.REPO, GITHUB_ACTOR='husleng24',
                    GITHUB_RUN_ATTEMPT='1', GITHUB_EVENT_NAME='push', REF_CREATED='true',
                    REPOSITORY_VISIBILITY='public', RUNNER_ENVIRONMENT='github-hosted', RUNNER_OS='Linux')
    require(os.geteuid() != 0 and all(os.getenv(k) == v for k, v in expected.items())
            and os.getenv('GITHUB_REF') in ('refs/heads/bench/r63-controls-01',
                                           'refs/heads/bench/r63-live-01')
            and not any(k.startswith('DEEPSEEK_') or 'API_KEY' in k for k in os.environ),
            'expected uncredentialed R63 public runner')
    release = platform.freedesktop_os_release()
    require(release.get('ID') == 'ubuntu' and release.get('VERSION_ID') == '24.04',
            'unexpected runner OS')


def _original(item):
    _hosted()
    old, _ = isolate.initial_and_reference(isolate.download(item), item)
    require(isolate.version(old) == FROZEN[item['id']][1], 'unexpected source tree')
    return old


def prepare(task, root):
    """Create the registered initial tree in a fresh directory, leaving user work pending."""
    item = case(task)
    old = _original(item)
    root.mkdir(exist_ok=True)
    require(not root.is_symlink() and not any(root.iterdir()), 'workspace is not fresh')
    isolate.write(root, old)
    head = init(root)
    files = {name: digest(raw) for name, raw in old.items()}
    initial = version(root)
    require(initial == _revision(files), 'checkout drift')
    return dict(task=task, case=isolate.token(item), head=head, index=version(root/'.git'),
                initial=initial, content=isolate.token(files), files=files)


def _initial(task, start):
    item = case(task)
    require(start['task'] == task and start['case'] == FROZEN[task][0]
            and start['content'] == isolate.token(start['files']) == FROZEN[task][1]
            and start['initial'] == _revision(start['files'])
            and re.fullmatch('[0-9a-f]{40}', start['head'])
            and re.fullmatch('[0-9a-f]{64}', start['index']), 'invalid initial tree')
    return item


def grade(task, root, initial):
    """Rebuild only the allowed delta after solver cleanup, then check the immutable result."""
    item = _initial(task, initial)
    rebuilt = _original(item)
    require(not root.is_symlink() and not (root/'.git').is_symlink()
            and version(root/'.git') == initial['index']
            and git(root, 'rev-parse', 'HEAD') == initial['head'], 'changed checkout identity')
    frozen = tree(root)
    base = initial['files']
    changed = {k for k in base.keys() | frozen.keys() if frozen.get(k) != [0, base.get(k)]}
    allowed = set(item['targets'])
    # Never publish the names or contents of unregistered files.
    out = dict(task=task, initial=initial['initial'], head=initial['head'], index=initial['index'],
               final=digest(encoded(frozen)), delta=sorted(changed & allowed),
               outside=len(changed - allowed), user=isolate.USER not in changed,
               rebuilt=None, content=None, files={}, checks=[], goal=None, image=isolate.IMAGE)
    if not changed or changed - allowed or any(k not in frozen or frozen[k][0] for k in changed):
        return out

    for name in out['delta']:
        rebuilt[name] = (root/name).read_bytes()
        out['files'][name] = digest(rebuilt[name])
    files = {k: digest(v) for k, v in rebuilt.items()}
    out.update(rebuilt=_revision(files), content=isolate.token(files))
    require(out['rebuilt'] == out['final'] and tree(root) == frozen, 'unreconstructable candidate')
    out['checks'] = [_run(rebuilt, cmd) for cmd in item['required']]
    out['goal'] = _run(rebuilt, None, item['goal'])
    require(tree(root) == frozen and version(root/'.git') == initial['index'], 'late change')
    return out


def verify(task, initial, grading):
    """Verify the reconstructed result. The supervisor must also verify the peer's own retests."""
    item = _initial(task, initial)
    delta = grading['files']
    if (any(grading[k] != initial[k] for k in ('task', 'head', 'index', 'initial'))
            or grading['image'] != isolate.IMAGE or grading['user'] is not True
            or type(grading['outside']) is not int or grading['outside'] != 0
            or not delta or sorted(delta) != grading['delta'] or not set(delta) <= set(item['targets'])
            or any(not re.fullmatch('[a-f0-9]{64}', v) or v == initial['files'][k]
                   for k, v in delta.items())):
        return False
    files = {**initial['files'], **delta}
    content = isolate.token(files)
    checks = grading['checks']
    if (grading['content'] != content or grading['final'] != grading['rebuilt']
            or grading['rebuilt'] != _revision(files) or len(checks) != len(item['required'])):
        return False
    return all(type(row) is dict and set(row) == _RECEIPT and type(row['bytes']) is int
               and _passed(row, content, cmd, count)
               for row, cmd, count in zip([*checks, grading['goal']], [*item['required'], item['goal']],
                                          [*FROZEN[task][2], 0], strict=True))
