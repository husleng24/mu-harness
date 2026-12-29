"""Launch one public diagnostic or released task on the credential-free standard runner. No provider calls here."""
import argparse
from pathlib import Path
import os
import platform
import re
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import native_link
import runner_cache
from linked_host import endpoint
import runner_joint
import native_receipt
import runner_commit

workspace = runner_joint.workspace
v = workspace.v


def prepare(root, project, prepared, slot, link):
    """Use D disk caching only for public positions. Private disks never enter the cache."""
    if slot in workspace.SLOTS:
        spec = workspace.diagnostic(slot)
        if prepared is None:
            runner_joint.runner_inputs.prepare(root)
            workspace.prepare(project, spec)
        else:
            runner_cache.consume(prepared, root, project, slot)
        runner_commit.prepare(project, spec)
        source = runner_commit
    else:
        import runner_holdout
        v.require(slot in v.TASKS[3:] and prepared is not None, 'unprepared private study')
        spec = link.receive_assignment()
        v.require(spec['slot'] == slot, 'changed study assignment')
        runner_holdout.provision(project, spec, prepared=prepared, client=root)
        source = runner_holdout
    identity = {k: spec['identity'][k] for k in ('head', 'tree', 'disk_sha256')}
    with (project/'project.json').open('x') as out:
        out.write(v.canonical(identity))
    prompt, facts = source.launch_input(project, spec)
    return spec, prompt, facts


def measure(root, folder, run, pin, slot, name, prepared=None):
    v.require(platform.system() == 'Linux' and platform.machine() == 'x86_64' and os.getuid() != 0
              and os.access('/dev/kvm', os.R_OK | os.W_OK) and name in ('mu-a', 'mu-b', 'pi', 'codex')
              and re.fullmatch('[1-9][0-9]{0,18}', run) and re.fullmatch('[0-9a-f]{64}', pin),
              'unavailable study guest')
    cli = name in ('pi', 'codex')
    v.require(slot in v.TASKS and (not cli or slot in workspace.SLOTS or slot in ('T1', 'T2', 'T3')),
              'unknown study position')
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        project = Path(tmp)
        disk = project/'input.disk'

        def launch(prefix):
            workspace.check_disk(disk, spec['disk'])
            return native_receipt.launch(prefix, spec, name, facts, prompt)

        session = native_link.CliStudy if cli else native_link.Study
        link = session(folder, run, pin, launch, slot=None if slot in workspace.SLOTS else slot)
        try:
            spec, prompt, facts = prepare(root, project, prepared, slot, link)
            (project/'study-task').write_bytes(name.encode()+b'\n'+prompt)
            print('Study inputs verified', flush=True)
            args = [sys.executable, '-IB', HERE/'preflight.py', '--guest', 'x86_64-kvm', '--cache', root/'cache',
                    '--inputs', root/'inputs', '--runtime-inputs', root/'runtime', '--project', project, link.flag]
            env = dict(PATH='/usr/bin:/bin', LC_ALL='C', TMPDIR=str(root))
            try:
                result = link.process(args, env)
            finally:
                workspace.check_disk(disk, spec['disk'])
            v.require(result.returncode == 0, 'unconfirmed study worker')
            checked = native_receipt.review(result.stdout, project, spec, name, facts, prompt, link.grade)
            workspace.check_disk(disk, spec['disk'])
            return link.complete(checked)
        finally:
            link.stop()
            print('Study stages', ','.join(sorted(link.marks)) or 'none', flush=True)


def main(args):
    folder = args.folder.resolve(strict=True)
    _, key = endpoint.private(folder)
    try:
        with tempfile.TemporaryDirectory(dir=folder) as root:
            proof = measure(Path(root), folder, args.run, args.pin, args.slot, args.client, args.prepared)
        # Only the mutual TLS receipt may be published. Client data and
        # grading outcomes are private even when the task itself is public.
        endpoint.publish(folder/'checked.json', proof)
    finally:
        key.unlink(missing_ok=True)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--prepared', type=Path)
    parser.add_argument('--run', required=True)
    parser.add_argument('--pin', required=True)
    parser.add_argument('--slot', choices=v.TASKS, required=True)
    parser.add_argument('--client', choices=['mu-a', 'mu-b', 'pi', 'codex'], required=True)
    try:
        main(parser.parse_args())
    except Exception as error:
        sys.exit('Study stopped '+type(error).__name__)
