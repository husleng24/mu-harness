"""Independently verify local DeepSWE inputs. No extraction, execution, network or selection."""
import argparse
import io
import os
from pathlib import Path
import re
import stat
import sys
import tarfile
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import holdout, images, inventory, seal
from goal.meter import APPROVAL
from goal.seal import smoke, v

INDEX = Path(__file__).with_name('holdout.json')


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


def source(name, files, locked, used):
    item = describe(name, files)
    upstream = item.pop('upstream')
    row = item['row']
    repo = row['origin']
    if locked:
        category = holdout.classify(v.label(upstream), files['solution/solution.patch'])
        v.require(locked == dict(id=name, repository=repo, image=item['image'], upstream=upstream, category=category)
                  and repo not in used, 'sealed source drift')
    row.update(repository=repo if locked else repo.rsplit('/', 1)[-1], approved=True,
               used=not locked, category=locked['category'] if locked else None)
    return item


def check_disk(path, disk):
    v.require(path.is_file() and not path.is_symlink() and not path.stat().st_mode & 0o222
              and v.integer(disk['bytes'], 1) % 512 == 0, 'expected a read-only disk')
    with path.open('rb') as stream:
        v.require(images.digest(stream) == ('sha256:'+disk['disk_sha256'], disk['bytes']), 'input disk changed')


def task(source, measured, folder):
    row = source['row']
    for k in ('f2p_total', 'p2p_total'):
        v.integer(measured[k], 1)
    v.require(measured == dict(id=row['id'], repository=row['origin'], image=source['image'],
                               head=measured['head'], tree=measured['tree'], f2p_total=row['f2p_total'],
                               p2p_total=row['p2p_total']), 'task source drift')
    disk = v.parse((folder/'disk.json').read_bytes())
    observed = v.parse((folder/'identity.json').read_bytes())
    head, tree = observed['head'], observed['tree']
    v.fingerprint(head, 40)
    v.fingerprint(tree, 40)
    v.require(observed['clean'] is True and (head, tree) == (measured['head'], measured['tree'])
              and observed['disk_sha256'] == disk['disk_sha256'], 'workspace identity mismatch')
    check_disk(folder/'input.disk', disk)
    v.require(head.startswith(source['base']), 'wrong baseline')
    return dict(row, head=head, tree=tree, image_sha256=disk['config_sha256'], input_sha256=disk['disk_sha256'])


def inputs(manifest, archive, locked, used):
    """Check the original locks before using any local measurements."""
    raw = APPROVAL.read_bytes()
    approval = v.parse(raw)
    v.require(approval['round'] == 'R34-R41'
              and approval['task_sets'] == dict(D=[manifest['tasks'][s]['repository'] for s in v.TASKS[:3]],
                                               V='3 sealed public repositories', T='3 sealed public repositories'),
              'incomplete authorization or materials')
    v.registration(manifest, [])
    fixed = holdout.locked(locked, manifest['seed'], v.parse(INDEX.read_bytes()))
    names = {s: fixed[s]['id'] if s in fixed else manifest['tasks'][s]['id'] for s in v.TASKS}
    v.require(len(set(names.values())) == len(v.TASKS), 'duplicate assignment')
    files = selected(archive, names.values())
    v.require(type(used) is list, 'missing repository history')
    used = set(map(repository, used))
    tasks = {s: source(n, files[n], fixed.get(s), used) for s, n in names.items()}
    v.require(len({r['row']['origin'] for r in tasks.values()}) == len(tasks), 'overlapping repositories')
    for s in v.TASKS[:3]:
        item = tasks[s]['row']
        v.require(all(item[k] == manifest['tasks'][s][k] for k in item if manifest['tasks'][s].get(k) is not None),
                  'diagnostic drift')
    return fixed, tasks, v.sha(raw)


def grader_input(root, locked, store, archive, slot):
    """Bind one private calibration to the initial disk probe and pinned archive.

    Return only the selected task metadata to the trusted caller. Do not
    publish it or use this as proof of a new boot or calibration.
    """
    fixed, pin = holdout.release(root, locked, slot)
    saved = v.parse((store/'draft'/(slot[0]+'.json')).read_bytes())[slot]
    name = fixed['id']
    files = selected(archive, [name])[name]
    current = source(name, files, fixed, set())
    disk = v.parse((store/slot/'disk.json').read_bytes())
    head, tree = saved['head'], saved['tree']
    v.fingerprint(head, 40)
    v.fingerprint(tree, 40)
    measured = dict(current['row'], head=head, tree=tree, image_sha256=disk['config_sha256'],
                    input_sha256=disk['disk_sha256'])
    fields = ('checksum', 'f2p_total', 'p2p_total', *v.TASK_DIGESTS)
    v.require(measured == saved and head.startswith(current['base']) and v.integer(disk['bytes'], 1) % 512 == 0
              and pin['assignment_sha256'] == v.object_digest([v.sha(APPROVAL.read_bytes()), measured])
              and all(pin[k] == measured[k] for k in ('delivery', *fields)), 'different grader input')
    identity = dict(head=head, tree=tree, clean=True, disk_sha256=pin['input_sha256'])
    return dict(slot=slot, id=name, image=current['image'], identity=identity,
                disk={k: disk[k] for k in ('config_sha256', 'disk_sha256', 'bytes')},
                **{k: pin[k] for k in fields})


def grader_result(manifest, spec, raw):
    """Reconcile one private pair with grader_input. Do not publish or release a slot here."""
    slot = spec['slot']
    v.require(slot in v.TASKS[3:] and type(raw) is bytes and 0 < len(raw) <= 65536,
              'invalid calibration receipt')
    pin = manifest['tasks'][slot]
    v.require(pin['id'] == v.object_digest(['id', spec['id']]) and pin['delivery'] == 'commit'
              and all(v.canonical(pin[k]) == v.canonical(spec[k])
                      for k in ('checksum', 'p2p_total', 'f2p_total', *v.TASK_DIGESTS)),
              'unrelated calibration')
    result = v.parse(raw)
    v.require(v.canonical(result).encode() == raw and set(result) == {'disk', 'identity', 'verifier_sha256', 'rows'}
              and all(v.canonical(result[k]) == v.canonical(spec[k]) for k in ('disk', 'identity', 'verifier_sha256'))
              and type(result['rows']) is list and len(result['rows']) == 2, 'wrong measured inputs')
    for row in result['rows']:
        v.require(set(row) == {'task', 'agent', 'checksum', 'valid', 'rewards', 'head', 'tree', 'patch_sha256',
                               'log_sha256', 'accelerator', 'job_sha256', 'initrd_sha256', 'memory_mib',
                               'cpu', 'guest_exit', 'elapsed_ms'}
                  and set(row['rewards']) == {'reward', 'p2p_passed', 'p2p_total', 'f2p_passed', 'f2p_total'}
                  and row['accelerator'] == 'kvm' and v.integer(row['elapsed_ms']) < 1_800_000,
                  'unexpected calibration output')
    group = 'R40/C/linux' if slot[0] == 'V' else 'R41/F/linux'
    v.check_control(manifest, group, 'grade_'+slot, result)
    return result


def prepare(manifest, archive, locked, materials, cache):
    """Return the private catalog and public summary after checking the seal in memory."""
    proof = v.parse((materials/'materials.json').read_bytes())
    fixed, tasks, authorization = inputs(manifest, archive, locked, proof['used_repositories'])
    v.require(proof['authorization_sha256'] == authorization and proof['archive_sha256'] == inventory.ARCHIVE
              and set(proof['tasks']) == set(v.TASKS), 'incomplete authorization or materials')
    rows, descriptors = [], {}
    for slot, info in tasks.items():
        row = task(info, proof['tasks'][slot], materials/slot)
        descriptors[row['id']] = dict(image=info['image'], expected_image_sha256=row['image_sha256'])
        rows.append(row)
    catalog = dict(source=smoke.DEEP[0], revision=smoke.DEEP[1], authorization_sha256=authorization, tasks=rows)
    draft, _ = seal.prepare(manifest, catalog, fixed)
    configs, layers = images.catalog(cache, descriptors)
    v.require(all(c['architecture'] == 'amd64' for c in configs.values()), 'incompatible image architecture')
    for key, (size, diff) in layers.items():
        images.verify(cache/key[7:], key, size, diff)
    return catalog, dict(count=len(rows), tasks_sha256=v.object_digest(draft['tasks']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('manifest', 'archive', 'locked', 'materials', 'cache'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--private', action='store_true', help='Emit catalog only to a fresh private file on stdout')
    args = parser.parse_args()
    try:
        if args.private:
            out = os.fstat(sys.stdout.fileno())
            v.require(stat.S_ISREG(out.st_mode) and out.st_uid == os.getuid() and not out.st_mode & 0o077
                      and out.st_nlink == 1 and out.st_size == 0, 'unsafe output')
        result, summary = prepare(v.parse(args.manifest.read_bytes()), args.archive, args.locked,
                                  args.materials, args.cache)
    except Exception:
        # Even an OS error or a missing key may contain a sealed identifier.
        parser.error('incomplete or inconsistent private inputs, no catalog emitted')
    print(v.canonical(result if args.private else summary))


if __name__ == '__main__':
    main()
