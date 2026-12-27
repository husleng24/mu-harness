"""Record one operator-reviewed formal diagnostic locally. No network, replay or key access."""
import argparse
import fcntl
import os
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import diagnostic_driver as d, hosted_proof

v = d.v


def record(private, folder, position, trial, digest):
    """Reassemble before appending. Stop on a collision or incomplete earlier write.

    The caller must verify retest decisions, provenance, redaction and the
    proposed outcome first. digest is the reviewed proposal file's SHA-256.
    An interrupted append must be inspected before any further action.
    """
    v.fingerprint(digest)
    root = d.ROOT
    v.require((root/'evidence').resolve() == root/'evidence' and not (root/'results.jsonl').is_symlink(),
              'unsafe output folder')
    with (root/'results.jsonl').open('a+b') as out:
        fcntl.flock(out, fcntl.LOCK_EX | fcntl.LOCK_NB)
        plan, prior = d.registered()
        out.seek(0)
        original = out.read()
        retests = d.load(folder, 'retests.json')
        proposal = d.assemble(private, folder, position, {int(k): flag for k, flag in retests.items()}, trial=trial)
        raw = (folder/'proposal.json').read_bytes()
        v.require(v.sha(raw) == digest and raw == (v.canonical(proposal)+'\n').encode(),
                  'changed reviewed proposal')
        row, data = proposal['row'], proposal['artifact']
        stage, task, version = position.split('/')
        name = position.lower().replace('/', '-')+f'-{trial}.json'
        v.require((row['stage'], row['task'], row['version'], row['trial']) == (stage, task, version, trial)
                  and row['artifact'] == 'evidence/trial-'+name and data['trace'] == 'evidence/trace-'+name,
                  'unexpected diagnostic identity')
        files = ((hosted_proof.path(task, version, trial), proposal['proof']),
                 (data['trace'], proposal['trace']), (row['artifact'], data))
        v.require(original.endswith(b'\n') and not any(os.path.lexists(root/path) for path, _ in files),
                  'partial or existing diagnostic')
        line = (v.canonical(row)+'\n').encode()
        history = prior+[(position, trial, row['sha256'], False, data['ledger_sha256'])]
        book = d.journal.Journal(private, plan)
        with tempfile.TemporaryDirectory() as tmp:
            staged = Path(tmp)/'evidence-review'
            shutil.copytree(root, staged, symlinks=True)
            for path, document in files:
                d.save(staged, path, document)
            (staged/'results.jsonl').write_bytes(original+line)
            expected, candidate, _, _, entries = v._review(staged)
            balance = book.status()
            v.require(candidate == plan and entries == history and position not in expected['missing']
                      and balance['pending'] is None and expected['summary']['total_units'] == balance['charged'],
                      'unreconciled diagnostic')

        out.seek(0)
        v.require(out.read() == original and d.registered() == (plan, prior), 'changed evidence')
        for path, document in files:
            d.save(root, path, document)
        v.require(out.write(line) == len(line), 'incomplete trial record')
        out.flush()
        os.fsync(out.fileno())
        report, candidate, _, _, entries = v._review(root)
        v.require(report == expected and candidate == plan and entries == history, 'append verification failed')
        book.close_reviewed(entries)
        return proposal['score']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('private', type=Path)
    parser.add_argument('folder', type=Path)
    parser.add_argument('position', choices=v.DIAGNOSTICS)
    parser.add_argument('trial', type=int, choices=(1, 2, 3))
    parser.add_argument('digest')
    args = parser.parse_args()
    try:
        print(v.canonical(record(**vars(args))))
    except Exception as exc:
        sys.exit('Record stopped '+type(exc).__name__)
