"""Use one authenticated private assignment. No job discovery, transport or guest launch."""
import re

import grade
from grade import catalog, images, v


def validate(spec):
    """Validate the exact single-task metadata allowed on the private channel."""
    fields = ('checksum', 'input_sha256', 'image_sha256', 'verifier_sha256', 'prompt_sha256', 'start_sha256')
    v.require(set(spec) == {'id', 'image', 'slot', 'disk', 'identity', 'f2p_total', 'p2p_total', *fields},
              'unexpected assignment fields')
    name, disk, identity = spec['id'], spec['disk'], spec['identity']
    v.require(set(disk) == {'config_sha256', 'disk_sha256', 'bytes'}
              and set(identity) == {'head', 'tree', 'disk_sha256', 'clean'}
              and re.fullmatch(re.escape(images.REGISTRY)+r':[A-Za-z0-9_.-]+', spec['image']),
              'unexpected assignment source')
    for kind in ('p2p_total', 'f2p_total'):
        v.integer(spec[kind], 1)
    v.require(re.fullmatch('[VT][123]', spec['slot']) and re.fullmatch('[a-z0-9-]+', name)
              and name not in v.D and identity['clean'] is True
              and identity['disk_sha256'] == disk['disk_sha256'] == spec['input_sha256']
              and disk['config_sha256'] == spec['image_sha256']
              and v.integer(disk['bytes'], 1) % 512 == 0, 'unexpected private assignment')
    for k in ('head', 'tree'):
        v.fingerprint(identity[k], 40)
    for k in fields:
        v.fingerprint(spec[k])
    return identity


def material(cache, archive, spec):
    """Read only the assigned archive directory and its matching image configuration."""
    identity = validate(spec)
    name = spec['id']
    files = catalog.selected(archive, [name])[name]
    v.require(files, 'unavailable assignment')
    source = catalog.describe(name, files)
    keys = ('checksum', 'f2p_total', 'p2p_total', 'prompt_sha256', 'verifier_sha256', 'start_sha256')
    v.require(identity['head'].startswith(source['base']) and source['image'] == spec['image']
              and all(v.canonical(source['row'][k]) == v.canonical(spec[k]) for k in keys),
              'unmatched private task')
    image = dict(image=spec['image'], expected_image_sha256=spec['image_sha256'])
    metadata, _ = images.catalog(cache, {name: image})
    v.require(metadata[name]['architecture'] == 'amd64', 'wrong image architecture')
    cfg = v.parse((cache/(name+'-config.json')).read_bytes())['config']
    return files, cfg


def job(cache, archive, spec, mode, *, delivery=None, bundle=None):
    """Only accept the reviewed output of catalog.grader_input over the private channel."""
    files, cfg = material(cache, archive, spec)
    name, identity = spec['id'], spec['identity']
    if mode == 'commit':
        v.require(delivery and delivery['base'] == identity['head'] and delivery['tree'] != identity['tree'],
                  'unrelated delivery')
    return grade.program(name, files, cfg, spec['image'], mode, delivery, bundle,
                         loopback_hosts=spec['slot'] == 'V1', release_review=spec['slot'] == 'T1')


def receipt(raw, spec, mode, expected, *, delivery=None):
    """Check a fresh boot and redact the task label before scoring with the frozen manifest."""
    identity = validate(spec)
    for key in ('job_sha256', 'initrd_sha256'):
        v.fingerprint(expected[key])
    task = v.object_digest(['id', spec['id']])
    row = grade.measured(raw, grade.result(raw, task, spec['checksum'], mode), expected)
    sectors = spec['disk']['bytes']//512
    v.require(row['accelerator'] == 'kvm' and b'ARCH=x86_64 KERNEL=' in raw
              and f'DISK=/dev/vda RO=1 SECTORS={sectors}'.encode() in raw.splitlines()
              and all(row[k] == identity[k] for k in ('head', 'tree')), 'unexpected private boot')
    if mode == 'commit':
        v.require(delivery and delivery['base'] == row['head'] and delivery['tree'] != row['tree']
                  and delivery['patch_sha256'] == row['patch_sha256'], 'commit replay mismatch')
    else:
        v.require(delivery is None, 'control received a delivery')
    v.rewards(spec, row['rewards'])
    return row
