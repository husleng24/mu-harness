"""Assign confidential, independently attested local task receipts without executing tasks."""
import argparse
import copy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_goal as v
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'harbor'))
import smoke

CATEGORIES = ('multi_file_bug', 'feature', 'long_chain')


def choose(pool, seed, occupied):
    # Assign six slots to distinct repositories. Augmenting paths can move
    # an earlier choice if a later category has only one eligible repository.
    ranked = {}
    for category in CATEGORIES:
        choices = [t for t in pool if t['category'] == category and t['repository'] not in occupied]
        ranked[category] = sorted(choices, key=lambda t: (v.object_digest([seed, t['id']]), t['id']))
    owners, selected = {}, {}

    def place(index, visited):
        for task in ranked[CATEGORIES[index % 3]]:
            repo = task['repository']
            if repo in visited:
                continue
            visited.add(repo)
            if repo not in owners or place(owners[repo], visited):
                owners[repo] = index
                selected[index] = task
                return True
        return False

    for i in range(6):
        v.require(place(i, set()), 'not enough eligible independent repositories across V/T')
    return [selected[i] for i in range(6)]


def prepare(manifest, catalog, fixed=None):
    """Return a redacted draft and private assignments. No file or authority changes."""
    draft = copy.deepcopy(manifest)
    v.registration(draft, [])
    v.require(not draft['plan_sha256'] and all(draft['tasks'][k] is None for k in v.TASKS[3:]),
              'refusing to replace an existing holdout')
    v.require((catalog['source'], catalog['revision']) == smoke.DEEP, 'wrong source or revision')
    v.fingerprint(catalog['authorization_sha256'])
    entries = {}
    excluded = set()
    for task in catalog['tasks']:
        name = v.label(task['id'])
        repo = v.label(task['repository'])
        v.require(name not in entries and type(task['approved']) is bool and type(task['used']) is bool,
                  'duplicate or missing task eligibility')
        entries[name] = task
        if task['used'] or name in v.D:
            excluded.add(repo)
        if not task['approved']:
            continue
        if name not in v.D:
            v.require(task['category'] in CATEGORIES, 'missing task category')
        v.require(task['delivery'] in ('commit', 'patch', 'worktree'), 'unsupported delivery')
        for field in ('checksum', *v.TASK_DIGESTS):
            v.fingerprint(task[field])
        for field in ('p2p_total', 'f2p_total'):
            v.integer(task[field], 1)
    source = v.parse(Path(__file__).with_name('source.json').read_bytes())['diagnostic']
    private = {}
    for key in v.TASKS[:3]:
        base = draft['tasks'][key]
        task = entries.get(base['id'])
        pinned = source[base['id']]
        v.require(task and task['approved'] and task['image_sha256'] == smoke.TASKS[base['id']][1]
                  and all(task[k] == pinned[k] for k in ('start_sha256', 'prompt_sha256', 'verifier_sha256'))
                  and all(task[k] == x for k, x in base.items() if x is not None),
                  'missing or changed diagnostic task')
        private[key] = task
    if fixed is None:
        pool = [t for t in entries.values() if t['approved'] and t['repository'] not in excluded]
        private.update(zip(v.TASKS[3:], choose(pool, draft['seed'], excluded)))
    else:
        v.require(set(fixed) == set(v.TASKS[3:]), 'incomplete sealed mapping')
        for key, frozen in fixed.items():
            task = entries.get(frozen['id'])
            v.require(task and task['approved'] and task['repository'] not in excluded
                      and task['repository'] == frozen['repository'] and task['category'] == frozen['category'],
                      'sealed task unavailable or ineligible')
            private[key] = task
    fields = ('id', 'repository', 'checksum', 'delivery', 'f2p_total', 'p2p_total', *v.TASK_DIGESTS)
    for key, task in private.items():
        public = {k: task[k] for k in fields}
        if key[0] in 'VT':
            for field in ('id', 'repository'):
                public[field] = v.object_digest([field, task[field]])
        public['assignment_sha256'] = v.object_digest([catalog['authorization_sha256'], task])
        draft['tasks'][key] = public
    v.require(len({t['checksum'] for t in private.values()}) == 9, 'duplicate task material')
    v.registration(draft, [])
    return draft, private


def resume(manifest, draft):
    """Recover only the committed redacted roster into a fresh, unfrozen private plan."""
    v.registration(manifest, [])
    tasks = draft['tasks']
    v.require(manifest['plan_sha256'] is None and manifest['seed'] == draft['seed']
              and all(manifest['tasks'][key] is None for key in v.TASKS[3:])
              and v.object_digest(tasks) == manifest['sealed_preparation']['tasks_sha256'],
              'changed or already restored roster')
    for key in v.TASKS[:3]:
        v.require(all(tasks[key][k] == x for k, x in manifest['tasks'][key].items()),
                  'diagnostic assignment changed')
    for key in v.TASKS[3:]:
        for field in ('id', 'repository'):
            v.fingerprint(tasks[key][field])
    current = copy.deepcopy(dict(manifest, tasks=tasks))
    v.registration(current, [])
    return current


def write(dest, draft, assignments):
    """Publish only to a fresh private directory. Write the draft last."""
    dest.mkdir(mode=0o700)
    for group in 'DVT':
        rows = {key: t for key, t in assignments.items() if key[0] == group}
        (dest / (group+'.json')).write_text(v.canonical(rows)+'\n')
    (dest / 'manifest.json').write_text(v.canonical(draft)+'\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('manifest', 'catalog', 'destination'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--locked', required=True, type=Path, help='Independent private assignment directory')
    args = parser.parse_args()
    from goal.holdout import locked
    try:
        manifest = v.parse(args.manifest.read_bytes())
        expected = v.parse(Path(__file__).with_name('holdout.json').read_bytes())
        fixed = locked(args.locked, manifest['seed'], expected)
        draft, assignments = prepare(manifest, v.parse(args.catalog.read_bytes()), fixed)
        write(args.destination, draft, assignments)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        parser.error(str(exc))
    print(v.canonical(dict(tasks_sha256=v.object_digest(draft['tasks']), count=len(assignments))))


if __name__ == '__main__':
    main()
