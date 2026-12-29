"""Verify a single hosted job before using its short-lived endpoint."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from . import link
from .cases import _encode, _read_bytes, _require, _unique

REPO = 'husleng24/mu-harness'
BRANCH = 'bench/r34-controls-01'
FLOW = '.github/workflows/deep-swe.yml'


def _read(args):
    # Only repeat read-only queries, never an application exchange.
    for delay in (0, 2, 5):
        time.sleep(delay)
        try:
            return subprocess.check_output(['gh', *args], timeout=45, stderr=subprocess.DEVNULL)
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
            pass
    raise RuntimeError('hosted metadata unavailable')


def api(route):
    return json.loads(_read(['api', f'repos/{REPO}/actions/runs{route}']))


def _validate(info, sha, run):
    _require(str(info['id']) == run and re.fullmatch('[1-9][0-9]{0,19}', run)
             and info['event'] == 'push' and info['actor']['login'] == REPO.split('/')[0]
             and info['head_branch'] == BRANCH and info['head_sha'] == sha
             and info['repository']['private'] is False and info['repository']['full_name'] == REPO
             and info['head_repository']['full_name'] == REPO and info['path'] == FLOW
             and info['run_attempt'] == 1, 'untrusted hosted job')


def _commit(pub, pin, count):
    def git(*args):
        return subprocess.check_output(['git', '-C', pub, *args]).strip()

    sha = git('rev-parse', 'HEAD').decode()
    _require(not git('status', '--porcelain') and re.fullmatch('[0-9a-f]{40}', sha)
             and re.fullmatch('[0-9a-f]{64}', pin) and 1 <= count <= 36, 'unexpected checkout')
    workflow = git('show', f'{sha}:{FLOW}')
    expected = f'"$GITHUB_RUN_ID" {pin} {count} || status=$?'.encode()
    _require(workflow.count(expected) == 1 and b'runs-on: ubuntu-24.04' in workflow
             and b'github-hosted' in workflow and b'persist-credentials: true' not in workflow,
             'job identity changed')
    return sha


def await_ready(folder, sha):
    run = None
    for _ in range(80):
        if not run:
            records = api(f'?head_sha={sha}')['workflow_runs']
            match = [r for r in records if r['path'] == FLOW]
            if not match:
                time.sleep(6)
                continue
            _require(len(match) == 1, 'ambiguous job')
            run = str(match[0]['id'])
            print('Hosted job', run, sha, flush=True)
        info = api('/'+run)
        _validate(info, sha, run)
        _require(info['status'] != 'completed', 'job stopped before handshake')
        if info['status'] == 'in_progress':
            candidates = api('/'+run+'/artifacts')['artifacts']
            if candidates:
                _require(len(candidates) == 1 and candidates[0]['name'] == 'r67-ready'
                         and not candidates[0]['expired'] and 0 < candidates[0]['size_in_bytes'] <= 8192,
                         'unexpected job artifact')
                with tempfile.TemporaryDirectory(dir=folder) as temp:
                    subprocess.run(['gh', 'run', 'download', run, '-R', REPO, '-n', 'r67-ready',
                                    '-D', temp], timeout=60, check=True, stderr=subprocess.DEVNULL)
                    item = Path(temp)/'ready.json'
                    _require(list(Path(temp).iterdir()) == [item], 'only readiness expected')
                    raw = _read_bytes(item, 4096, private=False)
                    link.endpoint.validate_ready(json.loads(raw, object_pairs_hook=_unique), run)
                    with (folder/'ready.json').open('xb') as f:
                        f.write(raw)
                _validate(api('/'+run), sha, run)
                return run
        time.sleep(6)
    raise TimeoutError('no confirmed endpoint')


def confirm_aborted(run, sha):
    """Only confirm cancellation and cleanup. This is never an authenticated grade."""
    _require(re.fullmatch('[1-9][0-9]{0,19}', run) and re.fullmatch('[0-9a-f]{40}', sha),
             'invalid cancelled job')
    info = api('/'+run)
    _validate(info, sha, run)
    _require(info['status'] == 'completed' and info['conclusion'] == 'cancelled', 'not cancelled')
    data = api('/'+run+'/jobs')
    _require(data['total_count'] == len(data['jobs']) == 1, 'unexpected jobs')
    job, = data['jobs']
    expected = [('Publish temporary address and public test certificate', 'success'),
                ('Confirm authenticated closure', 'cancelled'),
                ('Clear temporary test files', 'success')]
    labels = {k for k, _ in expected}
    _require(str(job['run_id']) == run and job['head_sha'] == sha and job['status'] == 'completed'
             and job['conclusion'] == 'cancelled'
             and [(s['name'], s['conclusion']) for s in job['steps'] if s['name'] in labels] == expected,
             'unconfirmed cancelled job cleanup')


def confirm(run, sha, proof):
    for _ in range(60):
        info = api('/'+run)
        _validate(info, sha, run)
        if info['status'] == 'completed':
            _require(info['conclusion'] == 'success', 'hosted cleanup unconfirmed')
            log = _read(['run', 'view', run, '-R', REPO, '--log'])
            lines = [line.split(b'Z R67 link ', 1)[1] for line in log.splitlines() if b'Z R67 link ' in line]
            _require(proof['run'] == run and lines == [_encode(proof)], 'unmatched closure')
            return
        time.sleep(4)
    raise TimeoutError('unconfirmed hosted cleanup')


@contextmanager
def connect(pub, count, publish):
    """Keep the key in a fresh private directory. Publish receives only a certificate digest."""
    _require(os.getuid() != 0, 'use a nonprivileged desktop account')
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        pin = link.identity(folder)
        publish(pin, count)
        sha = _commit(pub, pin, count)
        run = await_ready(folder, sha)
        yield folder, run, sha
