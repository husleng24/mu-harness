"""Screen a pinned archive offline. Print commitments only, never candidate identifiers."""
import argparse
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import secrets
import sys
import tarfile
import tempfile
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import inventory, seal
from goal.seal import smoke, v

CODE = set('py pyx go rs js ts tsx jsx mjs java scala c cc cpp cxx h hpp cs rb php kt swift ex lua dart hs'.split())
EXCLUDE = re.compile(r'(^|/)(__tests__|tests?|testing|fixtures?|examples?|docs?|benchmarks?|vendor|generated)(/|$)'
                     r'|(^|/)(test_|spec_)|[._-](test|tests|spec|generated)\.', re.I)
DECLARATION = re.compile(rb'\b(?:def|func|fn|function|class|struct|interface|enum|type|trait)\s+'
                         rb'(?:\([^()]*\)\s*)?([A-Za-z_]\w{3,})\b')


def classify(category, patch):
    changes = {}
    current = None
    for line in patch.splitlines():
        if line.startswith(b'diff --git '):
            current = None
        elif line.startswith(b'+++ b/'):
            name = line[6:].decode('utf-8', errors='replace')
            if name.rsplit('.', 1)[-1] in CODE and not EXCLUDE.search(name):
                current = changes.setdefault(name, [])
        elif current is not None and line.startswith(b'+'):
            current.append(line[1:])
    if category == 'bugfix':
        return 'multi_file_bug' if len(changes) >= 2 else None
    if category not in ('feature_request', 'enhancement') or not changes:
        return None
    # A directed path across three files is stronger evidence of cross-file
    # reasoning than patch length. Ambiguous declarations contribute no edges.
    owners = {}
    tokens = {}
    for name, lines in changes.items():
        code = b'\n'.join(lines)
        tokens[name] = set(re.findall(rb'\b[A-Za-z_]\w{3,}\b', code))
        for symbol in DECLARATION.findall(code):
            owners.setdefault(symbol, set()).add(name)
    unique = {symbol: next(iter(files)) for symbol, files in owners.items() if len(files) == 1}
    links = {name: {unique[token] for token in words if token in unique} - {name}
             for name, words in tokens.items()}
    for a in links:
        for b in links[a]:
            for c in links[b] - {a}:
                if len({PurePosixPath(path).parent for path in (a, b, c)}) >= 2:
                    return 'long_chain'
    return 'feature' if category == 'feature_request' else None


def inputs(archive_path):
    with archive_path.open('rb') as stream:
        raw = stream.read(3824407)
    v.require(v.sha(raw) == inventory.ARCHIVE, 'wrong archive')
    entries, patches = {}, {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        for member in archive:
            parts = member.name.split('/')
            if not member.isfile() or len(parts) < 4 or parts[:2] != ['deep-swe-'+smoke.DEEP[1], 'tasks']:
                continue
            name, rel = parts[2], '/'.join(parts[3:])
            if rel == 'task.toml':
                task = tomllib.loads(archive.extractfile(member).read().decode())
                meta = task['metadata']
                repo = meta['repository_url'].lower().rstrip('/').removeprefix('https://').removesuffix('.git')
                entries[name] = dict(id=name, repository=repo, upstream=meta['category'],
                                     image=task['environment']['docker_image'])
            elif rel == 'solution/solution.patch':
                patches[name] = archive.extractfile(member).read()
    v.require(len(entries) == 113 and entries.keys() == patches.keys(), 'incomplete archive')
    for name, task in entries.items():
        task['category'] = classify(task['upstream'], patches[name])
    return entries


def git(*args, **options):
    return subprocess.check_output(['git', '--no-replace-objects', *args],
                                   env=dict(os.environ, GIT_NO_LAZY_FETCH='1'), **options)


def history(tips):
    # Read local object contents as data. Never check out a previous version or
    # execute its scripts. Hash the sorted roots so an auditor can replay them.
    with tempfile.TemporaryFile() as index:
        objects = git('rev-list', '--objects', '--no-object-names', '--stdin',
                      input=('\n'.join(tips)+'\n').encode())
        index.write(objects)
        index.seek(0)
        with subprocess.Popen(['git', '--no-replace-objects', 'cat-file', '--batch'],
                              env=dict(os.environ, GIT_NO_LAZY_FETCH='1'),
                              stdin=index, stdout=subprocess.PIPE) as child:
            for _ in objects.splitlines():
                _, _, size = child.stdout.readline().split()
                data = child.stdout.read(int(size))
                v.require(len(data) == int(size) and child.stdout.read(1) == b'\n', 'incomplete local history')
                yield data
            v.require(child.wait() == 0, 'incomplete local history')


def seen_repositories(tasks, objects):
    markers = {}
    for name, task in tasks.items():
        for text in (name, task['repository'], task['image']):
            markers.setdefault(text.lower().encode(), set()).add(task['repository'])
    pattern = re.compile(b'|'.join(re.escape(token) for token in sorted(markers, key=len, reverse=True)))
    seen = set()
    for blob in objects:
        for match in pattern.finditer(blob.lower()):
            seen.update(markers[match.group()])
    return seen


def commitment(slot, task, blind):
    # Opaque even when the upstream universe is small enough to enumerate.
    v.fingerprint(blind)
    return v.object_digest([inventory.ARCHIVE, blind, slot, task])


def public_index(dest, seed):
    tips = json.loads((dest/'tips.json').read_text())
    result = dict(archive_sha256=inventory.ARCHIVE, history_sha256=v.object_digest(tips), seed=seed, slots={})
    for group in ('V', 'T'):
        blind = (dest/(group+'.blind')).read_text().strip()
        for key, task in v.parse((dest/(group+'.json')).read_bytes()).items():
            v.require(key.startswith(group), 'wrong group')
            result['slots'][key] = commitment(key, task, blind)
    return result


def locked(dest, seed, expected):
    v.require(public_index(dest, seed) == expected, 'changed private assignment or seed')
    result = {**v.parse((dest/'V.json').read_bytes()), **v.parse((dest/'T.json').read_bytes())}
    v.require(set(result) == set(v.TASKS[3:]), 'missing sealed slots')
    return result


def release(root, dest, slot):
    """Read one reviewed assignment locally. No authority to send it or run a trial."""
    v.require(slot in v.TASKS[3:], 'invalid holdout position')
    _, manifest, checks, attempts, _ = v._review(Path(root))
    v.require(manifest['plan_sha256'], 'unfrozen study')
    group = slot[0]
    v.holdout_ready(group, attempts, checks)
    blind = (dest/(group+'.blind')).read_text().strip()
    task = v.parse((dest/(group+'.json')).read_bytes())[slot]
    v.require(commitment(slot, task, blind) == manifest['holdout_commitments']['slots'][slot],
              'changed sealed slot')
    v.require(all(v.object_digest([k, task[k]]) == manifest['tasks'][slot][k]
                  for k in ('id', 'repository')), 'changed sealed identity')
    return task, manifest['tasks'][slot]


def write(dest, assignments, tips):
    dest.mkdir(mode=0o700)
    for filename, data in [('tips', tips), ('V', {k: t for k, t in assignments.items() if k[0] == 'V'}),
                           ('T', {k: t for k, t in assignments.items() if k[0] == 'T'})]:
        if filename in ('V','T'):
            fd = os.open(dest/(filename+'.blind'), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
            with os.fdopen(fd, 'w') as out:
                out.write(secrets.token_hex(32)+'\n')
                out.flush()
                os.fsync(out.fileno())
        fd = os.open(dest/(filename+'.json'), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
        with os.fdopen(fd, 'w') as out:
            out.write(v.canonical(data)+'\n')
            out.flush()
            os.fsync(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('archive', type=Path)
    parser.add_argument('private_dir', type=Path)
    parser.add_argument('--check', action='store_true', help='Recompute the existing private selection')
    args = parser.parse_args()
    manifest = v.parse(args.manifest.read_bytes())
    v.registration(manifest, [])
    tasks = inputs(args.archive)
    published = Path(__file__).with_name('holdout.json')
    if not args.check and published.exists():
        parser.error('a selection is already pinned, use --check')
    tips = (json.loads((args.private_dir/'tips.json').read_text()) if args.check
            else sorted(set(git('rev-parse', '--all').decode().splitlines())))
    v.require(tips and all(re.fullmatch('[a-f0-9]{40}', k) for k in tips), 'invalid history roots')
    used = seen_repositories(tasks, history(tips)) | {tasks[k]['repository'] for k in v.D}
    pool = [t for t in tasks.values() if t['category'] and t['repository'] not in used]
    gaps = {kind: 2-len({t['repository'] for t in pool if t['category'] == kind})
            for kind in seal.CATEGORIES}
    if any(n > 0 for n in gaps.values()):
        print(v.canonical(dict(missing={k: n for k, n in gaps.items() if n > 0})))
        return 1
    chosen = seal.choose(pool, manifest['seed'], used)
    assignments = dict(zip(v.TASKS[3:], chosen))
    if args.check:
        sealed = locked(args.private_dir, manifest['seed'], v.parse(published.read_bytes()))
        v.require(assignments == sealed, 'assignment drift')
    else:
        write(args.private_dir, assignments, tips)
    print(v.canonical(public_index(args.private_dir, manifest['seed'])))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
