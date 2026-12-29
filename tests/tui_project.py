#!/usr/bin/env python3
"""Task reports through the real offline workbench."""
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
from tui_layout import frame
from tui_pty import Terminal
from tui_shell import run


def show(term, *parts):
    return frame(term, 45, 115, lambda s: all(x in s for x in parts))


def reports(root):
    (root / 'expected').write_text('result')
    term = Terminal(root, dimensions=(45, 115))
    try:
        term.send(b'/track output\r')
        show(term, 'Task changes', 'output', 'baseline=selected')
        mark = len(term.data)
        term.send(b'write output result\r')
        term.send(term.approval(1, mark) + b'\r')
        show(term, 'COMPLETED   Run 1')
        term.send(b'/diff\r')
        show(term, 'net=created', '+result', 'replacements=1')
        term.send(b'/check output expected\r')
        show(term, 'snapshot=PASS', 'exact bytes')
        (root / 'output').write_text('changed by another process')
        term.send(b'/checks\r')
        show(term, 'snapshot=UNKNOWN', 'history=PASS', 'drift=yes')
        term.send(b'/new\r/permissions none\r/diff\r')
        show(term, 'Workspace read consent required')
        term.send(b'/quit\r')
        term.finish()
    finally:
        term.close()


def resume_in_memory(root):
    file = root / 'public-fact'
    file.write_text('EVIDENCE_ALPHA')
    term = Terminal(root, dimensions=(45, 115))
    try:
        term.command('read public-fact', 'COMPLETED   Run 1')
        file.unlink()
        mark = len(term.data)
        term.send(b'write never denied\r')
        term.approval(2, mark)
        term.command('no', 'REFUSED')
        term.command('/continue send recall', 'Preview /continue')
        term.command('/continue', 'Continue task')
        show(term, 'EVIDENCE_ALPHA', 'proposal', 'denied')
        term.command('/continue send recall', 'COMPLETED   Run 3')
        assert not (root / 'never').exists()
        term.command('/continue', 'Continue task')
        show(term, 'read public-fact', 'write never denied')
        term.command('/new', 'New empty session')
        file.write_text('TWO')
        term.command('read public-fact', 'COMPLETED   Run 4')
        file.unlink()
        term.command('/continue', 'Continue task')
        term.command('/continue send recall', 'COMPLETED   Run 5')
        show(term, 'TWO')
        mark = len(term.data)
        term.send(b'write expected cannot-overwrite\r')
        term.send(term.approval(6, mark) + b'\r')
        term.wait(b'COMPLETED   Run 6', mark)
        assert (root / 'expected').read_text() == 'result'
        term.command('write never blocked', 'Inspect /activity and /review')
        assert not (root / 'never').exists()
        term.command('/review confirm 6 2', 'Inspect /review')
        term.command('/review', 'Unconfirmed effect')
        term.command('/review confirm 6 2', 'Reconciliation recorded')
        term.send(b'/quit\r')
        term.finish()
    finally:
        term.close()


def coding_tools(root):
    file = root / 'config'
    file.write_text('a=0\nb=0\n')
    term = Terminal(root, dimensions=(45, 115))
    try:
        term.send(b'tool apply_edits {"path":"config","edits":[{"old_text":"a=0","new_text":"a=1"},'
                  b'{"old_text":"b=0","new_text":"b=2"}]}\r')
        ticket = term.approval()
        show(term, 'apply_edits', 'config', 'b=2')
        assert file.read_text() == 'a=0\nb=0\n'
        term.send(ticket + b'\r')
        show(term, 'COMPLETED   Run 1')
        assert file.read_text() == 'a=1\nb=2\n'
        mark = len(term.data)
        term.send(b'tool bash {"cwd":".","command":"touch unapproved"}\r')
        term.approval(2, mark)
        show(term, 'bash', 'touch unapproved', '/bin/bash with pipefail', 'outside the workspace')
        term.command('no', 'REFUSED   Run 2')
        term.command('tool bash {"command":"touch unapproved","cwd":"."}', 'Session stopped')
        assert not (root / 'unapproved').exists()
        term.command('\x15/new', 'New empty session')
        mark = len(term.data)
        term.send(b'tool bash {"command":"grep ^b= config | wc -l","cwd":"."}\r')
        term.send(term.approval(3, mark) + b'\r')
        show(term, 'COMPLETED   Run 3')
        term.send(b'/activity\r')
        show(term, 'child_exit=0', 'tool=bash')
        term.send(b'/quit\r')
        term.finish()
    finally:
        term.close()


def git_review(root):
    def git(*args):
        subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)

    git('init')
    file = root / 'prepared'
    file.write_text('base')
    git('add', 'prepared')
    git('-c', 'user.name=test', '-c', 'user.email=test@example.invalid', 'commit', '-m', 'base')
    file.write_text('in index')
    git('add', 'prepared')
    file.write_text('worktree')
    term = Terminal(root, ['--allow-exec'], dimensions=(45, 115))
    try:
        run(term, '/git', b'Git observation recorded')
        (root / 'untracked').touch()
        run(term, '/git', b'Git observation recorded')
        term.send(b'/diff\r')
        page = show(term, 'Git baseline', '# branch.oid', '1 MM', 'Git last complete refresh', '? untracked')
        assert '? untracked' not in page.split('Git last complete refresh')[0]
        term.send(b'/quit\r')
        term.finish()
    finally:
        term.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='mu-project-pty-') as tmp:
        reports(Path(tmp))
        resume_in_memory(Path(tmp))
        coding_tools(Path(tmp))
        git_review(Path(tmp))
    print('project: live snapshots and review passed')
