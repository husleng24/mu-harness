"""Build and boot a disconnected synthetic R71 client image on KVM or explicitly selected local TCG."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
AMD64 = ROOT/'tests/guest/amd64'
sys.path[:0] = [str(ROOT/'benchmarks'), str(AMD64)]
import matrix
from r67_r71 import calibration, native_image

RUNTIME = ('check_execution.py', 'check_collect.py', 'check_channel.py', 'check_delivery.py',
           'client.py', 'supervisor.py')
JOB = b'#!/bin/sh\nexec /usr/bin/python3 -IBS /r71/r67_r71/native_control.py\n'


def sources():
    return {f'app/runtime/{name}': (0o100644, (ROOT/'app/runtime'/name).read_bytes()) for name in RUNTIME}


def _digest(value):
    return type(value) is str and re.fullmatch('[0-9a-f]{64}', value)


def receipts(raw, code, pin):
    report = matrix.summary(raw, code)
    if not matrix.complete(report):
        # No arbitrary command output or caller-supplied data in public logs.
        for line in raw.decode(errors='replace').splitlines():
            if re.fullmatch(r'R71 (?:SHELL (?:bwrap|create|spawn|missing|absent|readonly|access|denied|sandbox|'
                            r'mount|background|helper|syntax|python|import|exec|space|directory|arguments|workspace|'
                            r'temporary|proc|bash|run|git|codex|interpreter|namespace|network|format|unknown|empty|'
                            r'malformed)|HELPER [0-9]{1,3} -?[0-9]{1,4}|'
                            r'START (repair|deny|budget)|STEP (?:_command|_trial|hooks|admit|pump|'
                            r'_upstream|exchange|authorize|_review|shell|begin_patch|finish_patch|isolated|'
                            r'_complete|terminal)|ERROR (?:[A-Za-z]{1,24}Error|SystemExit|TimeoutExpired|'
                            r'StopIteration|Unknown|NoPatch) -?\d{1,5}|POINT (?:native|codex|pi|cli|check)_'
                            r'[a-z_]{1,28}\.py \d{1,5}|POINT (?:guest|supervisor|streaming)\.py \d{1,5})', line):
                print(line)
            elif re.fullmatch(r'(?:GUEST_EXIT=\d{1,3}|(?:populated|frozen) [01])', line):
                print('R71 VM', line)
            elif match := re.search(r'File "/r71/[a-z0-9_]+/([a-z0-9_]+\.py)", line (\d+)', line):
                print('R71 FRAME', *match.groups())
            elif re.match(r'^(?:Timeout|Runtime|Value|FileNotFound|Permission|Import|ModuleNotFound|OS)Error:', line):
                print('R71 STOP', line.split(':', 1)[0])
        raise ValueError('unconfirmed R71 guest exit')
    rows = [json.loads(line[11:]) for line in raw.splitlines() if line.startswith(b'R71 RESULT ')]
    version = _release(rows)
    extra = {'binary_sha256', 'config_sha256'} | ({'node_sha256'} if pin['entry'] == 'pi' else set())
    if (set(version) != set(pin) | extra or any(version[k] != v for k, v in pin.items())
            or not all(_digest(version[k]) for k in extra)):
        raise ValueError('unconfirmed official entry')
    return dict(synthetic=True, log_sha256=report['log_sha256'], cleaned=True, controls=rows)


def _release(rows):
    if (type(rows) is not list or not all(type(row) is dict for row in rows)
            or [row.get('scenario') for row in rows] != ['repair', 'deny', 'budget']
            or type(rows[0].get('release')) is not dict):
        raise ValueError('missing synthetic controls')
    version = rows[0]['release']
    for row, counts in zip(rows, ([4, 3, 0], [2, 0, 1], [1, 1, 0]), strict=True):
        keys = {'scenario', 'counts', 'blocked', 'release', 'initial_sha256', 'final_sha256'}
        repaired = row['scenario'] == 'repair'
        if repaired:
            keys.update(('before', 'after', 'patch_sha256'))
            if (type(row.get('before')) is not int or type(row.get('after')) is not int
                    or row['before'] != 9 or row['after'] != 0 or not _digest(row.get('patch_sha256'))):
                raise ValueError('unconfirmed native repair')
        if (set(row) != keys or row['release'] != version or row['counts'] != counts
                or any(type(n) is not int for n in row['counts'])
                or row['blocked'] is not (row['scenario'] == 'budget')
                or not _digest(row['initial_sha256']) or not _digest(row['final_sha256'])
                or (row['initial_sha256'] != row['final_sha256']) != repaired):
            raise ValueError('invalid synthetic receipt')
    return version


def verify_trial(client, controls, trial, *, manifest_sha256, trial_cleaned):
    """Match run() and trial_demo.exercise() to the independently pinned native trial manifest.

    The caller must confirm teardown after exercise returns from both guests.
    This check returns the measured version only. It never registers a trial.
    """
    from r67_r71 import cases, record, verify_plan

    if (type(controls) is not dict or controls.get('synthetic') is not True
            or controls.get('cleaned') is not True or trial_cleaned is not True
            or not all(_digest(controls.get(k)) for k in ('image_sha256', 'runtime_sha256', 'log_sha256'))):
        raise ValueError('unconfirmed native controls or cleanup')
    release = _release(controls.get('controls'))
    if (client not in native_image.RELEASE or release.get('entry') != client
            or type(trial) is not dict or type(trial.get('version')) is not dict
            or trial['version'].get('entry') != client):
        raise ValueError('wrong native client')
    version = trial['version']
    verify_plan.native_version(version)
    expected = verify_plan.launch_config(client, record.policy({}))
    if (not _digest(manifest_sha256) or trial.get('manifest_sha256') != manifest_sha256
            or trial.get('config') != expected
            or trial.get('binary_sha256') != version['binary_sha256']
            or trial.get('product_sha256') != version['binary_sha256']
            or release != {k: v for k, v in version.items() if k != 'executor_sha256'}
            or version['executor_sha256'] != cases._digest([manifest_sha256, version['adapter_sha256']])):
        raise ValueError('native trial identity mismatch')
    return version.copy()


def run(inputs, cache, client, *, local=None):
    """Require all three native controls and confirmed shutdown in the selected deployment."""
    files = sources()
    manifest = {name: [mode, len(data), matrix.launch.digest(data)] for name, (mode, data) in files.items()}
    with calibration._system(inputs, files, manifest, local) as (args, folder, stream, _, seen):
        args[args.index('file:receipt')] = 'null'
        image = matrix.launch.Initramfs(stream)
        image.seen = seen
        pin = native_image.install(image, cache, client)
        image.add('suite', 0o100644, b'r71\n')
        image.add('job', 0o100755, JOB)
        image.add('privileged', 0o100600)
        image.finish()
        stream.seek(0)
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        output, code = calibration._boot(args, folder, stream.fileno(), local=local)
    result = receipts(output, code, pin)
    return dict(result, image_sha256=digest, runtime_sha256=matrix.launch.digest(matrix.canonical(manifest)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('client', choices=('pi', 'codex'))
    parser.add_argument('inputs', type=Path)
    parser.add_argument('cache', type=Path)
    options = parser.parse_args()
    print('R71 SYNTHETIC', matrix.canonical(run(options.inputs, options.cache, options.client)).decode())
