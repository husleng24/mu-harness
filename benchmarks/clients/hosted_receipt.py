"""Check public run metadata and download only its one-use endpoint and closure receipts.

The caller audits the pushed tree and workflow, including its exact preceding
commit, timeouts and desktop PEM pin. This reader grants no right to connect,
dispatch or replay. An interrupted GET can be repeated for the same run.
"""
import argparse
import io
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import channel_test as endpoint
from channel_fixture import _leaf
import verify_goal as v


REPO = 'husleng24/mu-harness'
BRANCH = 'bench/r34-controls-01'
WORKFLOW = '.github/workflows/deep-swe.yml'
WAIT = {'Await one '+kind+' and the independent grader': kind for kind in ('trial', 'rehearsal', 'calibration')}
CLEAN = 'Clear temporary test files'
READY = 'Publish temporary address and public test certificate'


def _api(path):
    # No URL or command from the runner. IDs are checked before interpolation.
    args = ['gh', 'api', '--hostname', 'github.com', '--method', 'GET', 'repos/'+REPO+'/actions/'+path]
    env = {k: os.environ[k] for k in ('HOME', 'PATH', 'GH_CONFIG_DIR') if k in os.environ}
    # The fixed GitHub metadata endpoints cover one job or at most two
    # artifacts. Reject unrelated material before parsing it into memory.
    limit = 8192 if path.endswith('/zip') else 131072
    with tempfile.TemporaryFile() as output:
        subprocess.run(args, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                       env=env, timeout=25, check=True)
        output.seek(0)
        result = output.read(limit+1)
    v.require(0 < len(result) <= limit, 'excessive or empty GitHub response')
    return result


def _file(path):
    info = path.lstat()
    v.require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= 4096, 'invalid local receipt')
    return path.read_bytes()


def _publish(path, raw):
    # Never replace a previous receipt, even on interruption between the two files.
    with tempfile.NamedTemporaryFile(dir=path.parent) as temp:
        temp.write(raw)
        temp.flush()
        os.fsync(temp.fileno())
        try:
            os.link(temp.name, path)
        except FileExistsError:
            v.require(_file(path) == raw, 'different previous receipt')


def find_run(head):
    """Select one initial push, without listing workflows or following previous jobs."""
    v.fingerprint(head, 40)
    deadline = time.monotonic()+180
    while time.monotonic() < deadline:
        try:
            page = v.parse(_api('runs?event=push&head_sha='+head+'&per_page=4'))
            rows = page['workflow_runs']
            v.require(page['total_count'] == len(rows) <= 4, 'partial run listing')
            if rows:
                selected, = [r for r in rows if r['path'] == WORKFLOW]
                v.require(selected['head_sha'] == head and selected['head_branch'] == BRANCH
                          and selected['actor']['login'] == 'husleng24' and selected['event'] == 'push'
                          and v.integer(selected['run_attempt']) == 1, 'wrong push')
                return str(v.integer(selected['id'], 1))
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            pass
        time.sleep(6)
    raise TimeoutError('run metadata unavailable')


def _accepted_step(step):
    # Only the two explicit pre-guest save steps are conditional on cache misses.
    return step['conclusion'] == 'success' or (step['conclusion'] == 'skipped' and step['name'] in
            ('Save verified public client inputs', 'Save verified public disk'))


def _job(run, head, linked):
    path = 'runs/'+run
    r = v.parse(_api(path))
    v.require(r['id'] == int(run) and r['head_sha'] == head and r['head_branch'] == BRANCH
              and r['actor']['login'] == 'husleng24' and r['event'] == 'push' and r['path'] == WORKFLOW
              and r['repository']['full_name'] == r['head_repository']['full_name'] == REPO
              and v.integer(r['run_attempt']) == 1, 'different workflow run')
    if r['status'] in ('queued', 'requested', 'pending') or (linked and r['status'] == 'in_progress'):
        return None
    status, result = ('completed', 'success') if linked else ('in_progress', None)
    v.require((r['status'], r['conclusion']) == (status, result), 'wrong run state')
    listing = v.parse(_api(path+'/jobs'))
    if not linked and not listing['total_count']:
        return None
    job, = listing['jobs']
    v.require(listing['total_count'] == 1 and job['run_id'] == int(run) and job['head_sha'] == head
              and v.integer(job['run_attempt']) == 1 and job['name'] == 'public-controls'
              and job['labels'] == ['ubuntu-24.04'], 'different job')
    if not linked and job['status'] == 'queued':
        return None
    v.require((job['status'], job['conclusion']) == (status, result), 'wrong job state')
    steps = job['steps']
    if not linked and not any(s['name'] in WAIT and s['status'] == 'in_progress' for s in steps):
        if any(s['name'] == READY and s['conclusion'] == 'success' for s in steps):
            v.require(not any(s['status'] == 'in_progress' for s in steps), 'different active step')
        v.require(not any((s['conclusion'] is not None and not _accepted_step(s)) or
                          (s['name'] in WAIT and s['status'] == 'completed') for s in steps), 'missed readiness')
        return None
    names = [step['name'] for step in steps]
    current, = [i for i, name in enumerate(names) if name in WAIT]
    if linked:
        v.require(names.count(CLEAN) == 1 and names.index(CLEAN) > current, 'missing cleanup')
    else:
        v.require([i for i, step in enumerate(steps) if step['status'] == 'in_progress'] == [current],
                  'ambiguous active step')
    v.require(names.count(READY) == 1 and names.index(READY) < current
              and all(s['status'] == 'completed' and _accepted_step(s)
                      for s in (steps if linked else steps[:current])), 'incomplete job')
    return dict(run=run, head=head, job=v.integer(job['id'], 1), mode=WAIT[names[current]])


def _download(run, head, tag, artifacts):
    artifact, = [a for a in artifacts if a['name'] == 'r34-'+tag]
    ref = artifact['workflow_run']
    v.require(ref['id'] == int(run) and ref['head_sha'] == head and ref['head_branch'] == BRANCH
              and artifact['expired'] is False and v.integer(artifact['size_in_bytes'], 1) <= 8192,
              'invalid archive metadata')
    number = v.integer(artifact['id'], 1)
    payload = _api('artifacts/'+str(number)+'/zip')
    digest = v.sha(payload)
    v.require(artifact['digest'] == 'sha256:'+digest and len(payload) == artifact['size_in_bytes'],
              'different archive')
    name = 'ready.json' if tag == 'ready' else 'checked.json'
    with zipfile.ZipFile(io.BytesIO(payload)) as data:
        entry, = data.infolist()
        v.require(entry.orig_filename == name and 0 < entry.file_size <= 4096, 'unexpected archive member')
        raw = data.read(entry)
    return raw, dict(tag=tag, artifact=number, archive_sha256=digest, payload_sha256=v.sha(raw))


def _verify(folder, job, artifacts, linked):
    cert, key = endpoint.private(folder)
    run, head = job['run'], job['head']
    raw, data = _download(run, head, 'ready', artifacts)
    peer = endpoint.validate_ready(v.parse(raw), run)
    pins = dict(client_sha256=v.sha(_leaf(_file(cert))), server_sha256=v.sha(_leaf(peer)))
    v.require(pins['client_sha256'] != pins['server_sha256'], 'duplicate certificate')
    ready = dict(job, **pins, **data)
    if linked:
        v.require(not os.path.lexists(key) and _file(folder/'ready.json') == raw, 'unconfirmed endpoint cleanup')
        checked, data = _download(run, head, 'linked', artifacts)
        v.require(checked == _file(folder/'checked.json'), 'different peer receipt')
        proof = v.parse(checked)
        v.fingerprint(proof['transcript_sha256'])
        v.require(proof == dict(pins, run=run, tls='TLSv1.3', exchanges=v.integer(proof['exchanges'], 1),
                                transcript_sha256=proof['transcript_sha256']), 'different TLS closure')
        report = {**job, **data, **proof, 'cleanup': True}
    else:
        _publish(folder/'ready.json', raw)
    _publish(folder/'hosted-ready.json', (v.canonical(ready)+'\n').encode())
    if not linked:
        return ready
    _publish(folder/'hosted-linked.json', (v.canonical(report)+'\n').encode())
    return report


def receive(folder, run, head, tag):
    """Wait for one phase and atomically retain checked local bytes and a redacted report.

    Use ready before attaching, and linked after the desktop closed and
    destroyed its key. Both require the same private one-run directory.
    No poll ever sends a project, a credential file or local evidence.
    """
    v.require(re.fullmatch('[1-9][0-9]{10,13}', run) and tag in ('ready', 'linked'), 'invalid receipt selection')
    v.fingerprint(head, 40)
    endpoint.private(folder)
    linked = tag == 'linked'
    # Allow the 1300 s ready loop plus metadata propagation. The application
    # owns its separate trial clock and calls linked only after TLS closure.
    deadline = time.monotonic()+1390
    while time.monotonic() < deadline:
        try:
            job = _job(run, head, linked)
            if job:
                listing = v.parse(_api('runs/'+run+'/artifacts'))
                rows = listing['artifacts']
                v.require(listing['total_count'] == len(rows) <= 1+linked, 'unexpected artifacts')
                if len(rows) == 1+linked:
                    return _verify(folder, job, rows, linked)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            # Only public GETs are safe to repeat. Validation failures are final.
            time.sleep(6)
            continue
        time.sleep(12)
    raise TimeoutError('receipt unavailable')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('run')
    parser.add_argument('head')
    parser.add_argument('tag', choices=('ready', 'linked'))
    args = parser.parse_args()
    try:
        run = find_run(args.head) if args.run == 'auto' and args.tag == 'ready' else args.run
        print(v.canonical(receive(args.folder, run, args.head, args.tag)), flush=True)
    except Exception as error:
        sys.exit('Hosted verification stopped '+type(error).__name__)
