"""One trusted KVM launch and private grading receipt. Never forward the raw guest console."""
import base64
from pathlib import Path
import re
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner_client
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'goal'))
import collect
import runner_commit

v = collect.v
CHUNK = 48*1024
REPORT = 262144
_PROJECT = ('JOINT_', 'DISK=', 'WORKSPACE', 'WORK_JOB_EXIT=', 'NATIVE_', 'EDIT_', 'DELIVERY_')
_INVENTORY = ('SOURCE ', 'ENTRY ', 'INITRD ', 'FILES ')
_CLEAN = ['NATIVE_DETACHED=1', 'WORK_JOB_EXIT=0', 'WORKSPACE_UNMOUNTED=1']


def _decode(encoded, limit):
    v.require(type(encoded) is str and 0 < len(encoded) <= 4*((limit+2)//3), 'invalid encoded size')
    raw = base64.b64decode(encoded, validate=True)
    v.require(len(raw) <= limit and base64.b64encode(raw).decode() == encoded, 'invalid encoded record')
    return raw


def _inventory(lines):
    lock = v.parse((runner_client.HERE/'sources.json').read_bytes())
    v.require(list(lock) == ['mu-a', 'mu-b'], 'unexpected client list')
    for row in lock.values():
        v.require(set(row) == {'commit', 'count', 'digest'}, 'unexpected source record')
        v.fingerprint(row['commit'], 40)
        v.fingerprint(row['digest'])
        v.integer(row['count'], 1)
    expected = [f"SOURCE {key} {row['commit']} {row['count']} {row['digest']}" for key, row in lock.items()]
    inventory = [line for line in lines if line.startswith(_INVENTORY)]
    entries = {}
    for name in ('clients/bin/node', 'clients/codex/bin/codex', 'clients/pi/dist/bundle/cli.js'):
        line, = [s for s in inventory if s.startswith('ENTRY '+name+' ')]
        entries[name] = line.split(' ', 2)[2]
        v.fingerprint(entries[name])
        expected.append(line)
    initrd, = [line.removeprefix('INITRD ') for line in inventory if line.startswith('INITRD ')]
    files, = [line.removeprefix('FILES 1764 ') for line in inventory if line.startswith('FILES 1764 ')]
    v.fingerprint(initrd)
    v.fingerprint(files)
    expected += ['FILES 1764 '+files, 'INITRD '+initrd]
    v.require(inventory == expected, 'wrong diagnostic source or package inventory')
    return dict(sources=lock, entries=entries, installed_files=1764, installed_sha256=files, initrd_sha256=initrd)


def launch(raw: bytes, spec: dict, name: str, facts: dict, prompt: bytes) -> bytes:
    """Verify one measured boot up to the first exchange. Supply runner_commit.launch_input facts.

    The desktop separately compares the actual client build, limits and
    prompt to the registered version, or to its explicit synthetic rehearsal.
    The actual prompt digest stays distinct from the public task's digest.
    """
    v.require(type(raw) is bytes and 0 < len(raw) <= 16*1024**2 and raw.endswith(b'\n')
              and name in ('mu-a', 'mu-b', 'pi', 'codex') and type(prompt) is bytes and 0 < len(prompt) <= 16384
              and b'\0' not in prompt, 'invalid native launch')
    if 'slot' in spec:
        import heldout_grade
        heldout_grade.validate(spec)
        slot, task = spec['slot'], spec
        v.require(v.sha(prompt) == spec['prompt_sha256'], 'different private prompt')
    else:
        slot, _, task = runner_commit.workspace.source(spec)
    identity, disk = spec['identity'], spec['disk']
    expected = {k: task[k] for k in ('start_sha256', 'prompt_sha256', 'verifier_sha256')}
    expected.update(input_sha256=disk['disk_sha256'], image_sha256=disk['config_sha256'])
    v.require(facts == expected, 'wrong task facts')
    lines = raw.decode().splitlines()
    records = list(runner_client.check_receipts._records(lines))
    v.require([k for k, _ in records] == ['HOST_GUEST', 'Linux', 'BUILD', 'BUILD']
              and records[0][1] == 'x86_64 kvm' and records[1][1].split()[-2:] == ['x86_64', 'GNU/Linux'],
              'wrong native boot')
    start = lines.index('HOST_GUEST x86_64 kvm')
    stamp, = [line for line in lines if line.startswith('STUDY_PLATFORM ')]
    limits = re.fullmatch(r'STUDY_PLATFORM 2 8192 none ([1-9][0-9]{12})', stamp)
    v.require(limits and start and lines[start-1] == stamp, 'unverified machine parameters')
    v.require(not any(line.startswith(_INVENTORY) for line in lines[start:]), 'late package inventory')
    inventory = _inventory(lines[:start])
    builds = {}
    for key, (_, build) in zip(inventory['sources'], records[2:], strict=True):
        client, digest = build.split(' ')
        v.fingerprint(digest)
        v.require(client == key and digest not in builds.values(), 'wrong diagnostic build')
        builds[key] = digest
    v.require(lines.index('BUILD mu-b '+builds['mu-b']) < lines.index('JOINT_DISKS=verified'),
              'workspace before build')
    head, tree = identity['head'], identity['tree']
    settings = {}
    if name in ('pi', 'codex'):
        path = 'clients/pi/dist/bundle/cli.js' if name == 'pi' else 'clients/codex/bin/codex'
        binary = inventory['entries'][path]
        settings['config_sha256'] = lines[-1].split(' ')[-1]
        v.fingerprint(settings['config_sha256'])
    else:
        binary = builds[name]
    ready = f"NATIVE_READY {name} {v.sha(prompt)} {head} {tree} {binary} 70 393216"
    if settings:
        ready += ' '+settings['config_sha256']
    v.require(lines[-1] == ready and [s for s in lines if s.startswith(_PROJECT)] == [
        'JOINT_DISKS=verified', f"DISK=/dev/vda RO=1 SECTORS={disk['bytes']//512}",
        'WORKSPACE=ext4 BLOCK_SIZE=4096 AVAILABLE=5242880', ready], 'invalid diagnostic workspace')
    report = v.canonical(dict(inventory, cpu=2, memory_bytes=8192*2**20, network='no-network',
                              boot_ms=int(limits[1]), name=name, task=slot, arch='x86_64', accelerator='kvm',
                              head=head, tree=tree, binary_sha256=binary, builds=builds, **settings,
                              max_requests=70, max_tokens=393216, facts=facts, prompt=prompt.decode(),
                              task_sha256=v.sha(prompt))).encode()
    v.require(len(report) <= 65536, 'launch capacity')
    return report


def _end(encoded):
    """Check the terminal envelope. Only the desktop can reconcile the native intents and OBS records."""
    end = v.parse(_decode(encoded, REPORT))
    v.require(set(end) == {'counts', 'returncode', 'changes', 'commands', 'stderr'}
              and type(end['counts']) is list and len(end['counts']) == 3, 'unexpected diagnostic fields')
    model, yes, no = map(v.integer, end['counts'])
    rc = v.integer(end['returncode'])
    v.require(model <= 70 and yes+no <= model*8 and rc in (0, 1, 3)
              and (rc != 3 or model == 70), 'invalid terminal counters')
    raw = _decode(end['stderr'], 32768)
    lines = raw[:-1].decode('ascii').split('\n')
    v.require(raw.endswith(b'\n') and 1 <= len(lines) <= 634 and all(0 < len(s) <= 256 for s in lines),
              'invalid diagnostic length')
    suffix = (f'seq={1+model+yes+no} posts={model} replies={model} allowed={yes} denied={no} '
              f'channel_failed=0 closed=1 completed={int(rc == 0)}')
    stage = lines[-1].split(' ', 2)
    v.require(len(stage) == 3 and stage[0] == 'ATTEMPT' and stage[2] == suffix, 'unconfirmed native exit')
    if stage[1] == 'stage=result':
        v.require([s.partition(' ')[0] for s in lines[:3]] == ['SUBMISSION', 'SESSION', 'HOST']
                  and all(re.fullmatch(r'[A-Z]+( [a-z_]+=-?[0-9]+)+', s) for s in lines[:3])
                  and all(re.fullmatch(r'OBS( [0-9]+){5}|DECISION( [0-9]+){3} (?:-|[a-z_]+)', s)
                          for s in lines[3:-1]), 'unexpected native diagnostics')
    else:
        v.require(stage[1] in ('stage=open', 'stage=run', 'stage=consent_denied')
                  and rc == 1 and not model and len(lines) == 1, 'invalid startup stop')

    changes, commands = end['changes'], end['commands']
    v.require(type(changes) is dict and type(commands) is dict and commands.keys() <= changes.keys()
              and len(changes) <= yes, 'unmeasured command')
    for key, pair in changes.items():
        v.require(re.fullmatch('[1-9][0-9]{0,2}', key) and 2 <= int(key) <= model*9
                  and type(pair) is dict and set(pair) == {'before_sha256', 'after_sha256'}, 'invalid change')
        for digest in pair.values():
            v.fingerprint(digest)
    for command in commands.values():
        v.require(type(command) is dict and set(command) == {'mode', 'status', 'bytes'}
                  and command['mode'] in ('execute', 'git') and v.integer(command['status']) <= 255
                  and v.integer(command['bytes']) <= 131072, 'unconfirmed project command')
    return end


def _collection(project, identity, encoded, parts):
    body = _decode(encoded, 1024)
    limit = collect.grade.BUNDLE_BYTES
    v.require(len(parts) <= (limit+CHUNK-1)//CHUNK, 'excessive bundle parts')
    with tempfile.TemporaryDirectory(dir=project) as tmp:
        folder = Path(tmp)/'collection'
        folder.mkdir(mode=0o700)
        (folder/'receipt.json').write_bytes(body)
        if parts:
            with (folder/'candidate.bundle').open('xb') as output:
                for index, line in enumerate(parts):
                    prefix = f'NATIVE_PART {index} '
                    v.require(line.startswith(prefix), 'bad bundle sequence')
                    chunk = _decode(line[len(prefix):], min(CHUNK, limit-output.tell()))
                    v.require(index == len(parts)-1 or len(chunk) == CHUNK, 'short bundle part')
                    output.write(chunk)
        try:
            pair = collect.read(identity['head'], 0, tmp)
        except collect.Unavailable as error:
            # Only a verified collector rejection permits an independent nop grade.
            v.require(str(error) in ('no_commit', 'empty_commit', 'non_ancestor', 'bundle_capacity'),
                      'invalid frozen collection')
            pair = None, None
    record = v.parse(body)
    original = record['tree'] == identity['tree']
    if record['status'] != 'non_ancestor':
        v.require(original == (record['status'] in ('no_commit', 'empty_commit')), 'inconsistent collected tree')
    return record, pair


def review(raw, project, spec, name, facts, prompt, grade_callback):
    """Review the closed client console, acknowledge EOF once, then grade independently.

    Require a successful outer process exit before calling. The caller binds
    launch_sha256 to the earlier launch and keeps this receipt private.
    Do not retry on failure, including a failed acknowledgement or grade.
    """
    v.require(type(raw) is bytes and 0 < len(raw) <= 16*1024**2 and raw.endswith(b'\n'), 'incomplete console')
    prefix, marker, suffix = raw.partition(b'NATIVE_READY ')
    ready, lf, rest = suffix.partition(b'\n')
    header = launch(prefix+marker+ready+lf, spec, name, facts, prompt)
    lines = rest.decode().splitlines()
    v.require(not any(s.startswith(_INVENTORY+('STUDY_PLATFORM ',)) for s in lines), 'late inventory')
    guest = runner_client.guest_report(raw.decode().splitlines(), study=True)
    guest.pop('synthetic')
    tags = [s for s in lines if s.startswith(_PROJECT)]
    v.require(len(tags) >= 5 and tags[0].startswith('NATIVE_END ') and tags[1].startswith('NATIVE_COLLECTION ')
              and tags[-3:] == _CLEAN and lines.index('WORKSPACE_UNMOUNTED=1') < lines.index('memory.peak'),
              'missing diagnostic teardown')
    packet = tags[0].partition(' ')[2]
    if name in ('pi', 'codex'):
        import cli_receipt
        end = v.parse(_decode(packet, REPORT))
        git = cli_receipt.check(name, end)
    else:
        end = _end(packet)
        git = any(c['mode'] == 'git' for c in end['commands'].values())
    record, pair = _collection(project, spec['identity'], tags[1].partition(' ')[2], tags[2:-3])
    v.require(record['status'] == 'no_commit' or git, 'unapproved Git effect')
    runner_commit.workspace.check_disk(project/'input.disk', spec['disk'])
    grade_callback()
    if 'slot' in spec:
        import runner_holdout
        independent = runner_holdout.evaluate(project, spec, *pair)
    else:
        independent = runner_commit.evaluate(project, spec, *pair)
    v.require(independent['task'] == v.parse(header)['task'], 'unrelated independent grade')
    report = v.canonical(dict(launch_sha256=v.sha(header), log_sha256=v.sha(raw), guest=guest,
                              unmounted=True, end=end, collection=record, independent=independent)).encode()
    v.require(len(report) <= REPORT, 'diagnostic receipt capacity')
    return report
