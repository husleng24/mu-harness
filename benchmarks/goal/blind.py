"""Offline private preparer. Print one aggregate commitment or a slot, never a task."""
import argparse
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import catalog, images, inventory, rootfs, seal
from goal.seal import smoke, v


def registered(manifest, archive, locked, history):
    draft = v.parse(manifest.read_bytes())
    used = v.parse(history.read_bytes())['used_repositories']
    fixed, tasks, approval = catalog.inputs(draft, archive, locked, used)
    v.require(not draft['plan_sha256'] and all(draft['tasks'][k] is None for k in fixed),
              'already frozen')
    blinds = [(locked/(g+'.blind')).read_text().strip() for g in 'VT']
    stamp = v.object_digest([blinds, draft['seed'], draft['tasks'], inventory.ARCHIVE, approval, used, tasks])
    return stamp, draft, fixed, tasks, approval


def pin(manifest, archive, locked, history):
    return registered(manifest, archive, locked, history)[0]


def private(folder):
    info = folder.lstat()
    v.require(folder.is_dir() and not folder.is_symlink() and info.st_uid == os.getuid()
              and not info.st_mode & 0o077, 'private directory required')


def checked(manifest, archive, locked, history, expected, cache, index_sha256):
    stamp, draft, fixed, tasks, approval = registered(manifest, archive, locked, history)
    v.require(stamp == expected, 'changed task material')
    for slot in v.TASKS[:3]:
        pinned = draft['tasks'][slot]
        v.require(pinned['image_sha256'] in (None, smoke.TASKS[pinned['id']][1]), 'diagnostic image drift')
        tasks[slot]['expected_disk'] = pinned['input_sha256']
    raw = (cache/'index.json').read_bytes()
    v.require(v.sha(raw) == index_sha256, 'changed acquisition index')
    return draft, fixed, tasks, approval, v.parse(raw)


def assemble(cache, index, crane, store, slot, info):
    private(store)
    target = store/slot
    if target.exists() or target.is_symlink():
        raise FileExistsError('occupied slot')
    name = info['row']['id']
    raw = (cache/(name+'-manifest.json')).read_bytes()
    manifest = v.parse(raw)
    v.require(v.sha(raw) == index[info['image']], 'unbound image')
    config = manifest['config']['digest'].removeprefix('sha256:')
    v.fingerprint(config)
    v.require(info.get('expected_config', config) == config, 'image differs from frozen task')
    if name in v.D:
        v.require(config == smoke.TASKS[name][1], 'diagnostic image drift')
    task = dict(image=info['image'], manifest_sha256=v.sha(raw), expected_image_sha256=config)
    with tempfile.TemporaryDirectory(dir=store) as tmp:
        folder = Path(tmp)
        disk = rootfs.export(cache, name, crane, folder/'input.disk', task=task)
        v.require(info.get('expected_disk') in (None, disk['disk_sha256']), 'disk drift')
        if 'expected_config' in info:
            catalog.check_disk(folder/'input.disk', disk)
        (folder/'disk.json').write_text(v.canonical(disk))
        folder.rename(target)
    return disk


def export(manifest, archive, locked, history, expected, cache, index_sha256, crane, store, slot):
    _, _, tasks, _, index = checked(manifest, archive, locked, history, expected, cache, index_sha256)
    assemble(cache, index, crane, store, slot, tasks[slot])


def restore(manifest, archive, locked, history, expected, cache, index_sha256, crane, store, slot,
            frozen, tasks_sha256):
    """Rebuild into a new directory only if it matches the retained task commitment."""
    _, _, tasks, _, index = checked(manifest, archive, locked, history, expected, cache, index_sha256)
    draft = v.parse(frozen.read_bytes())
    v.registration(draft, [])
    v.require(v.object_digest(draft['tasks']) == tasks_sha256, 'changed frozen roster')
    task, info = draft['tasks'][slot], tasks[slot]
    v.fingerprint(task['input_sha256'])
    v.require(task['checksum'] == info['row']['checksum']
              and info.get('expected_disk') in (None, task['input_sha256']), 'wrong frozen task')
    info.update(expected_disk=task['input_sha256'], expected_config=task['image_sha256'])
    assemble(cache, index, crane, store, slot, info)


# The trusted observer runs this job in the existing disposable guest, never on the host.
PROBE = b"""set -eu
NONCE=@NONCE@
disk=$(sha256sum /dev/vda)
mount -t tmpfs -o size=6g,nodev,nosuid tmpfs /mnt
tar -xzf /dev/vda -C /mnt
for entry in app app/.git dev dev/null; do
    test ! -L "/mnt/$entry"
done
mkdir -p /mnt/dev
touch /mnt/dev/null
mount --bind /dev/null /mnt/dev/null
chown -R 1000:1000 /mnt/app
env -i PATH=/usr/bin:/bin HOME=/tmp /usr/sbin/chroot --userspec=1000:1000 --groups= /mnt /bin/bash -eu -c '
cd /app
status=$(git status --porcelain)
test -z "$status"
git rev-parse HEAD HEAD^{tree}
' >/run/ids 2>/run/probe-errors
printf 'IDENTITY %s %s %s %s\\n' "$NONCE" "${disk%% *}" "$(head -1 /run/ids)" "$(tail -1 /run/ids)"
"""


def observe(probe, path, disk):
    nonce = secrets.token_hex(32)
    job = PROBE.replace(b'@NONCE@', nonce.encode())
    raw = probe(path, job)
    log = raw.decode().replace('\r', '')
    sectors = disk['bytes']//512
    job_id, initrd, arch, device, identity, status = (line for line in log.splitlines() if line)
    v.require(job_id == f'JOB {v.sha(job)} MEMORY_MIB 8192 CPUS 2'
              and re.fullmatch('INITRD [a-f0-9]{64}', initrd)
              and re.fullmatch(r'ARCH=x86_64 KERNEL=\S+ NET=lo', arch)
              and device == f'DISK=/dev/vda RO=1 SECTORS={sectors}'
              and identity.startswith('IDENTITY ') and status == 'GUEST_EXIT=0', 'incomplete probe')
    _, challenge, digest, commit, tree = identity.split()
    v.fingerprint(commit, 40)
    v.fingerprint(tree, 40)
    v.require(challenge == nonce and digest == disk['disk_sha256'], 'unrelated guest observation')
    for name, payload in [('probe.job', job), ('probe.log', raw)]:
        with (path.parent/name).open('xb') as out:
            out.write(payload)
    return commit, tree


def receipts(folder):
    names = ['disk.json', 'probe.job', 'probe.log']
    if (folder/'boot.raw').exists():
        names.append('boot.raw')
    return {key: v.sha((folder/key).read_bytes()) for key in names}


def reproduce(cache, index, crane, store, slot, info, disk, original, reserve):
    folder = store/slot
    path = folder/'input.disk'
    catalog.check_disk(path, disk)
    v.require(disk == v.parse((folder/'disk.json').read_bytes()), 'changed disk receipt')
    v.require(shutil.disk_usage(store).free >= reserve+disk['bytes'], 'insufficient rebuild space')
    with tempfile.TemporaryDirectory(dir=store) as temp:
        rebuilt = assemble(cache, index, crane, Path(temp), slot, info)
        other = Path(temp)/slot/'input.disk'
        v.require(other.is_file() and not other.is_symlink() and not path.samefile(other),
                  'expected an independent disk')
        compared = 0
        with path.open('rb') as left, other.open('rb') as right:
            while True:
                a, b = left.read(1024*1024), right.read(1024*1024)
                if a != b or not a:
                    identical = not a and not b and compared == disk['bytes']
                    break
                compared += len(a)
        record = dict(rebuilt=rebuilt, compared_bytes=compared, identical=identical and disk == rebuilt,
                      receipts=receipts(folder))
        with (folder/'rebuild.json').open('x') as out:
            out.write(v.canonical(record))
        v.require(record['identical'] and shutil.disk_usage(store).free >= reserve, 'unverified reproduction')
    # Never remove a substituted file, even if it has the same bytes.
    current = path.lstat()
    v.require(os.path.samestat(original, current) and current.st_ctime_ns == original.st_ctime_ns
              and current.st_nlink == 1, 'original disk replaced')
    path.unlink()
    return record


def freeze(manifest, archive, locked, history, expected, cache, index_sha256, crane, store, probe,
           *, discard_reproducible_disks=False):
    """Trusted driver only. probe(disk_path, job_bytes) returns fresh successful boot stdout bytes."""
    private(store)
    v.require(type(discard_reproducible_disks) is bool, 'explicit disk retention choice required')
    v.require(not any(store.iterdir()) and callable(probe), 'fresh workspace and observer required')
    draft, fixed, tasks, approval, index = checked(manifest, archive, locked, history, expected, cache, index_sha256)
    rows, disks, records = [], {}, {}
    if discard_reproducible_disks:
        reserve = v.parse(images.SOURCE.read_bytes())['storage_mb']*1024**2
    for slot, info in tasks.items():
        disk = disks[slot] = assemble(cache, index, crane, store, slot, info)
        path = store/slot/'input.disk'
        if discard_reproducible_disks:
            original = path.lstat()
            v.require(shutil.disk_usage(store).free >= reserve+disk['bytes'], 'insufficient rebuild space')
        head, tree = observe(probe, path, disk)
        v.require(head.startswith(info['base']), 'wrong baseline')
        if discard_reproducible_disks:
            records[slot] = reproduce(cache, index, crane, store, slot, info, disk, original, reserve)
        rows.append(dict(info['row'], head=head, tree=tree, image_sha256=disk['config_sha256'],
                         input_sha256=disk['disk_sha256']))
    for slot, disk in disks.items():
        folder = store/slot
        if discard_reproducible_disks:
            v.require(records[slot] == v.parse((folder/'rebuild.json').read_bytes())
                      and records[slot]['receipts'] == receipts(folder)
                      and disk == v.parse((folder/'disk.json').read_bytes())
                      and not os.path.lexists(folder/'input.disk'), 'changed reproduction evidence')
        else:
            catalog.check_disk(folder/'input.disk', disk)
    result, assignments = seal.prepare(draft, dict(source=smoke.DEEP[0], revision=smoke.DEEP[1],
                                       authorization_sha256=approval, tasks=rows), fixed)
    seal.write(store/'draft', result, assignments)
    return dict(tasks_sha256=v.object_digest(result['tasks']), count=len(assignments))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    common = argparse.ArgumentParser(add_help=False)
    for key in ('manifest', 'archive', 'locked', 'history'):
        common.add_argument(key, type=Path)
    commands.add_parser('pin', parents=[common])
    cmd = argparse.ArgumentParser(add_help=False, parents=[common])
    cmd.add_argument('expected')
    cmd.add_argument('cache', type=Path)
    cmd.add_argument('index_sha256')
    cmd.add_argument('crane', type=Path)
    cmd.add_argument('store', type=Path)
    cmd.add_argument('slot', choices=v.TASKS)
    commands.add_parser('export', parents=[cmd])
    restore_cmd = commands.add_parser('restore', parents=[cmd])
    restore_cmd.add_argument('frozen', type=Path)
    restore_cmd.add_argument('tasks_sha256')
    args = vars(parser.parse_args(argv))
    try:
        action = args.pop('action')
        if action == 'pin':
            print(pin(**args))
        else:
            (restore if action == 'restore' else export)(**args)
            print(args['slot'])
    except Exception:
        parser.error('private preparation failed')


if __name__ == '__main__':
    main()
