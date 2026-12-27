"""Mac verification of one HTTPX A rehearsal. No live journal, credential or provider access."""
import argparse
import base64
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]/'docs/acceptance/r34-r41'
sys.path.insert(0, str(HERE))
import native_link
from linked_host import connection, endpoint
from native_rehearsal import Rehearsal, v


def verify_launch(raw, slot, version, manifest, prior, identity):
    """Verify measured inputs before constructing a pipe or replying to its open request."""
    data = v.parse(raw)
    task = manifest['tasks'][slot]
    name = {'A': 'mu-a', 'B': 'mu-b'}[version]
    program = manifest['versions'][version]
    expected = {k: task[k] for k in v.TASK_DIGESTS}
    v.require(type(data.get('prompt')) is str and data['task'] == slot and data['name'] == name and data['facts'] == expected
              and data['arch'] == program['arch'] == 'x86_64' and data['accelerator'] == 'kvm'
              and (data['max_requests'], data['max_tokens']) == (70, 393216)
              and all(data[k] == prior[k] for k in ('installed_files', 'installed_sha256', 'entries', 'sources', 'builds'))
              and data['binary_sha256'] == program['binary_sha256'] == data['builds'][name]
              and data['sources'][name]['commit'] == program['commit'] and data['head'] == identity['head']
              and data['tree'] == identity['tree'] and expected['input_sha256'] == identity['disk_sha256']
              and data['task_sha256'] == expected['prompt_sha256'] == v.sha(data['prompt'].encode())
              and v.canonical(data).encode() == raw, 'unverified native launch')
    v.fingerprint(data['initrd_sha256'])
    return data


def confirm(practice, launch, raw):
    checked = v.parse(raw)
    end, record, grade = (checked[k] for k in ('end', 'collection', 'independent'))
    commands = end['commands']
    v.require(checked['launch_sha256'] == v.object_digest(launch) and checked['unmounted'] is True
              and checked['guest']['guest_exit'] == checked['guest']['final_populated'] == 0
              and end['counts'] == list(practice.counts) and set(commands) == {'8', '10'}
              and commands['8']['mode'] == 'execute' and commands['10']['mode'] == 'git'
              and commands['8']['status'] == commands['10']['status'] == 0
              and commands['10']['bytes'] == 41 and record['status'] == 'collected'
              and record['tip'] == practice.tip and record['base'] == launch['head'] and record['tree'] != launch['tree']
              and grade['task'] == 'D1' and grade['delivery'] == 'commit' and grade['ancestor'] is True
              and all(grade[k] == record[k] for k in ('tip', 'tree', 'patch_sha256', 'bundle_sha256', 'base'))
              and all(grade[k] == launch['facts'][k] for k in ('input_sha256', 'verifier_sha256'))
              and grade['accelerator'] == 'kvm' and grade['guest_exit'] == 0
              and grade['rewards'] == dict(reward=0, p2p_passed=1404, p2p_total=1404, f2p_passed=0, f2p_total=108),
              'unverified rehearsal')
    result = practice.finish(base64.b64decode(end['stderr'], validate=True), end['returncode'],
                             changes={int(k): row for k, row in end['changes'].items()})
    return dict(result, launch={k: val for k, val in launch.items() if k != 'prompt'},
                guest=checked['guest'], log_sha256=checked['log_sha256'], collection=record, independent=grade,
                commands=commands, unmounted=True, model_requests=0, result_sha256=v.sha(raw))


def rehearse(channel, manifest, prior):
    launch = practice = None

    def admit(raw):
        nonlocal launch, practice
        launch = verify_launch(raw, 'D1', 'A', manifest, prior, prior['identity'])
        practice = Rehearsal(launch['prompt'].encode())
        print('Verified measured A/D1 launch', flush=True)
        return practice

    counts, raw, proof = native_link.conversation(channel, admit)
    v.require(counts == (6, 5, 0), 'wrong rehearsal count')
    return proof, confirm(practice, launch, raw)


def main(path, run):
    _, key = endpoint.private(path)
    try:
        manifest = v.parse((ROOT/'manifest.json').read_bytes())
        prior = v.parse((ROOT/'evidence/linked-kvm.json').read_bytes())
        proof, result = rehearse(connection(path, run), manifest, prior)
        endpoint.publish(path/'checked.json', proof)
        endpoint.publish(path/'rehearsal.json', result)
        print('Reviewed synthetic source edit and negative grade', flush=True)
    finally:
        key.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--run', required=True)
    opts = parser.parse_args()
    os.umask(0o077)
    try:
        main(opts.folder, opts.run)
    except Exception as error:
        # Never print a remote payload. The failing local call sites suffice for diagnosis.
        while error.__context__ is not None:
            error = error.__context__
        trace = error.__traceback__
        while trace:
            print(Path(trace.tb_frame.f_code.co_filename).name, trace.tb_lineno, flush=True)
            trace = trace.tb_next
        sys.exit('Rehearsal stopped '+type(error).__name__)
