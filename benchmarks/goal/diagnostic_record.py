"""Record one operator-reviewed formal observation locally. No network, replay or key access."""
import argparse
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import diagnostic_driver as d, hosted_proof

v = d.v


@contextmanager
def _locked():
    root = d.ROOT
    records = root/'results.jsonl'
    v.require((root/'evidence').resolve() == root/'evidence' and records.is_file() and not records.is_symlink(),
              'unsafe output folder')
    with records.open('a+b') as out:
        fcntl.flock(out, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield out


def _reviewed(folder, proposal, digest):
    raw = (folder/'proposal.json').read_bytes()
    v.require(v.sha(raw) == digest and raw == (v.canonical(proposal)+'\n').encode(),
              'changed reviewed proposal')


def _append(out, private, plan, prior, key, row, files, history):
    """Validate the complete staged record before publishing any files under the lock."""
    root = d.ROOT
    out.seek(0)
    original = out.read()
    v.require(original.endswith(b'\n') and not any(os.path.lexists(root/path) for path, _ in files),
              'partial or existing evidence')
    line = (v.canonical(row)+'\n').encode()
    book = d.journal.Journal(private, plan)
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp)/'evidence-review'
        shutil.copytree(root, staged, symlinks=True)
        for path, document in files:
            d.save(staged, path, document)
        (staged/'results.jsonl').write_bytes(original+line)
        expected, candidate, _, _, entries = v._review(staged)
        balance = book.status()
        # An independently verified external interruption closes its bill,
        # but leaves the position missing until a separately approved replacement.
        invalid = history != prior and history[-1][3]
        v.require(candidate == plan and entries == history and (key in expected['missing']) == invalid
                  and balance['pending'] is None and expected['summary']['total_units'] == balance['charged'],
                  'unreconciled record')

    out.seek(0)
    v.require(out.read() == original and d.registered() == (plan, prior), 'changed evidence')
    for path, document in files:
        d.save(root, path, document)
    v.require(out.write(line) == len(line), 'incomplete record')
    out.flush()
    os.fsync(out.fileno())
    report, candidate, _, _, entries = v._review(root)
    v.require(report == expected and candidate == plan and entries == history, 'append verification failed')
    if history != prior:
        book.close_reviewed(entries)


def calibration(private, folder, slot, locked, store, archive, digest):
    """Publish exactly one independently reviewed no-op/oracle pair without charging the journal."""
    from goal import calibration_driver
    v.fingerprint(digest)
    v.require(slot in v.TASKS[3:], 'unexpected calibration slot')
    with _locked() as out:
        plan, prior = d.registered()
        proposal = calibration_driver.review(private, folder, slot, locked, store, archive)
        _reviewed(folder, proposal, digest)
        group = v.grader_group(slot)
        stage, version, platform = group.split('/')
        path = f'evidence/calibration-{slot.lower()}.json'
        row = dict(kind='control', stage=stage, version=version, platform=platform, task='grade_'+slot,
                   trial=1, commit=proposal['commit'], artifact=path, sha256=digest)
        _append(out, private, plan, prior, group+'/'+row['task'], row, [(path, proposal)], prior)


def transport(private, folder, version, digest):
    """Account for an unscored synthetic transport control without closing a paid journal entry."""
    from goal import control_driver
    v.fingerprint(digest)
    v.require(version in control_driver.CLIENT, 'unknown client')
    with _locked() as out:
        plan, prior = d.registered()
        proposal = control_driver.review(private, folder, version)
        _reviewed(folder, proposal, digest)
        path = f'evidence/transport-{version.lower()}.json'
        row = dict(kind='control', stage='R41', task='transport', version=version, platform='linux', trial=1,
                   commit=proposal['commit'], artifact=path, sha256=digest)
        _append(out, private, plan, prior, f'R41/{version}/linux/transport', row, [(path, proposal)], prior)


def record(private, folder, position, trial, digest):
    """Reassemble before appending. Stop on a collision or incomplete earlier write.

    The caller must verify retest decisions, provenance, redaction and the
    proposed outcome first. digest is the reviewed proposal file's SHA-256.
    An interrupted append must be inspected before any further action.
    """
    v.fingerprint(digest)
    with _locked() as out:
        plan, prior = d.registered()
        retests = d.load(folder, 'retests.json')
        proposal = d.assemble(private, folder, position, {int(k): flag for k, flag in retests.items()}, trial=trial)
        _reviewed(folder, proposal, digest)
        row, data = proposal['row'], proposal['artifact']
        stage, task, version = position.split('/')
        name = position.lower().replace('/', '-')+f'-{trial}.json'
        v.require((row['stage'], row['task'], row['version'], row['trial']) == (stage, task, version, trial)
                  and row['artifact'] == 'evidence/trial-'+name and data['trace'] == 'evidence/trace-'+name,
                  'unexpected diagnostic identity')
        files = ((hosted_proof.path(task, version, trial), proposal['proof']),
                 (data['trace'], proposal['trace']), (row['artifact'], data))
        history = prior+[(position, trial, row['sha256'], False, data['ledger_sha256'])]
        _append(out, private, plan, prior, position, row, files, history)
        return proposal['score']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('private', type=Path)
    parser.add_argument('folder', type=Path)
    parser.add_argument('position', choices=v.ORDER)
    parser.add_argument('trial', type=int, choices=(1, 2, 3))
    parser.add_argument('digest')
    args = parser.parse_args()
    try:
        print(v.canonical(record(**vars(args))))
    except Exception as exc:
        sys.exit('Record stopped '+type(exc).__name__)
