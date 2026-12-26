"""Inspect a pinned local archive as data. Never extract it or reveal any holdout identifier."""
import argparse
from collections import Counter, defaultdict
import io
from pathlib import Path
import sys
import tarfile
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal.seal import smoke, v

ARCHIVE = '2c3178146ae5d5e4dce988691e90e79c608fcc9d2ea0c9f20ac96e137f73b94b'


def inspect(path):
    with path.open('rb') as stream:
        raw = stream.read(3824406 + 1)
    v.require(v.sha(raw) == ARCHIVE, 'archive digest changed')
    root = 'deep-swe-' + smoke.DEEP[1]
    diagnostic = {}
    tests = defaultdict(dict)
    prompts = {}
    repos, categories = set(), Counter()
    used, bugs = set(), set()
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        for member in archive:
            parts = member.name.split('/')
            if not member.isfile() or len(parts) < 4 or parts[:2] != [root, 'tasks']:
                continue
            name, rel = parts[2], '/'.join(parts[3:])
            if rel != 'task.toml':
                if name in v.D:
                    if rel == 'instruction.md':
                        prompts[name] = v.sha(archive.extractfile(member).read())
                    if rel.startswith('tests/'):
                        tests[name][rel] = v.sha(archive.extractfile(member).read())
                continue
            task = tomllib.loads(archive.extractfile(member).read().decode('utf-8'))
            meta, env = task['metadata'], task['environment']
            v.require(task['task']['name'] == 'datacurve/'+name and env['os'] == 'linux'
                      and task['agent']['network_mode'] == task['verifier']['network_mode'] == 'no-network'
                      and task['verifier']['environment_mode'] == 'separate'
                      and (env['cpus'], env['memory_mb'], env['storage_mb']) == (2, 8192, 20480),
                      'unexpected isolation or task resources')
            repos.add(meta['repository_url'])
            categories[meta['category']] += 1
            if meta['category'] == 'bugfix':
                bugs.add(meta['repository_url'])
            if name in v.D:
                used.add(meta['repository_url'])
                diagnostic[name] = dict(start_sha256=v.object_digest(meta['base_commit_hash']),
                                        image=env['docker_image'], expected_image_sha256=smoke.TASKS[name][1],
                                        verifier_config_sha256=v.object_digest(task['verifier']))
    v.require(set(diagnostic) == set(v.D) == set(prompts) == set(tests), 'incomplete diagnostic set')
    for name, entry in diagnostic.items():
        entry.update(prompt_sha256=prompts[name],
                     verifier_sha256=v.object_digest([entry.pop('verifier_config_sha256'), tests[name]]))
    return dict(archive_sha256=ARCHIVE, count=sum(categories.values()), repositories=len(repos),
                categories=dict(categories), other_bugfix_repositories=len(bugs-used),
                diagnostic=diagnostic, cpu=2, memory_mb=8192, storage_mb=20480)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    print(v.canonical(inspect(parser.parse_args().archive)))
