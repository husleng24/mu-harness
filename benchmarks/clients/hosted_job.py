"""Render or audit a public diagnostic workflow using local Git objects only.

The caller must compare the destination branch tip with before immediately
before a non-forced push. This module neither reads the remote nor writes files.
"""
import hashlib
import os
from pathlib import Path
import re
import subprocess


BASE = '2d696ead3bfbff41bb78ff917fb3949296cbaaf8'
BRANCH = 'bench/r34-controls-01'
WORKFLOW = '.github/workflows/deep-swe.yml'
# BASE with the single reviewed runner_commit.py receipt change. No
# grader program, guest, task, model or client source may change with it.
DATABASE_TREE = bytes.fromhex('68526eb8aba2899cec9819acadc852c58f3cd50fd068cdfc3192c17a4cdaca89')
ARGS = re.compile(rb'--slot (D[123]) --client (mu-[ab]) --run "\$GITHUB_RUN_ID" --pin ([a-f0-9]{64})')


def _check(ok):
    if not ok:
        raise ValueError('unverified hosted job')


def _git(*args):
    env = dict(PATH=os.environ['PATH'], GIT_NO_LAZY_FETCH='1', GIT_TERMINAL_PROMPT='0')
    return subprocess.check_output(['git', '--no-replace-objects', '-c', 'protocol.allow=never', *args],
                                   cwd=Path(__file__).resolve().parents[2], env=env,
                                   stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)


def _tree(commit):
    # Compare every path, mode, object type and ID. Only the workflow blob
    # and the two tree IDs containing it may differ, including empty trees.
    raw = _git('ls-tree', '--full-tree', '-r', '-t', '-z', commit)
    for entry in (b'040000 tree .github', b'040000 tree .github/workflows',
                  b'100644 blob '+WORKFLOW.encode()):
        prefix, path = entry.rsplit(b' ', 1)
        rule = rb'(?<![^\x00])'+prefix+rb' [0-9a-f]{40}\t'+re.escape(path)+rb'\x00'
        raw, n = re.subn(rule, entry+b'\0', raw)
        _check(n == 1)
    return hashlib.sha256(raw).digest()


def _selection(commit, pin, slot, client):
    _check(re.fullmatch('[a-f0-9]{40}', commit) and re.fullmatch('[a-f0-9]{64}', pin)
           and slot in ('D1', 'D2', 'D3') and client in ('mu-a', 'mu-b'))


def _render(template, before, pin, slot, client):
    before_field, = re.findall(rb"github.event.before == '[a-f0-9]{40}'", template)
    original, = [m.group() for m in ARGS.finditer(template)]
    for old, new in (
            (before_field, f"github.event.before == '{before}'".encode()),
            (original, f'--slot {slot} --client {client} --run "$GITHUB_RUN_ID" --pin {pin}'.encode()),
            (b'name: HTTPX native rehearsal', b'name: Native diagnostic trial'),
            (b'timeout-minutes: 45', b'timeout-minutes: 255'),
            (b'{1..950}', b'{1..13600}'),
            (b'Await one rehearsal and the independent grader', b'Await one trial and the independent grader'),
            (b'Publish only synthetic receipt', b'Publish only redacted receipt')):
        _check(template.count(old) == 1)
        template = template.replace(old, new)
    return template


def _history(head):
    source = _git('cat-file', 'blob', BASE+':'+WORKFLOW)
    _check(f'branches: [{BRANCH}]'.encode() in source and f"github.ref == 'refs/heads/{BRANCH}'".encode() in source)
    pins = {ARGS.search(source)[3].decode()}
    last, report = BASE, None
    if head != BASE:
        locked = _tree(BASE)
        lines = _git('log', '--first-parent', '--no-notes', '--no-show-signature', '--no-color',
                     '--format=%H %T %P', head, '^'+BASE).decode('ascii').strip().splitlines()
        for row in reversed(lines):
            commit, tree, parent = row.split()
            _check(parent == last)
            raw = _git('cat-file', 'blob', commit+':'+WORKFLOW)
            match, = ARGS.findall(raw)
            slot, client, pin = [part.decode() for part in match]
            if slot == 'D3':
                locked = DATABASE_TREE
            _check(_tree(commit) == locked)
            _check(pin not in pins and raw == _render(source, parent, pin, slot, client))
            pins.add(pin)
            last = commit
            report = dict(base=BASE, before=parent, head=commit, tree=tree, branch=BRANCH,
                          workflow_sha256=hashlib.sha256(raw).hexdigest(), pin=pin, slot=slot, client=client)
    _check(last == head)
    return source, pins, report


def render(before, pin, slot, client):
    """Return exact workflow bytes for one fresh desktop PEM SHA-256 and known predecessor."""
    _selection(before, pin, slot, client)
    source, pins, _ = _history(before)
    _check(pin not in pins)
    return _render(source, before, pin, slot, client)


def verify(head, pin, slot, client):
    """Return a redacted summary only for a direct, single-parent, reviewed trial commit."""
    _selection(head, pin, slot, client)
    _, _, report = _history(head)
    _check(report and (report['pin'], report['slot'], report['client']) == (pin, slot, client))
    return report
