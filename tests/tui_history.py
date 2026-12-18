#!/usr/bin/env python3
"""Private session management via the actual offline workbench and real files."""
import fcntl
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import zlib
from contextlib import closing
from pathlib import Path
sys.dont_write_bytecode = True
from tui_pty import BINARY, Terminal
from tui_session import composer, screen
from tui_layout import frame


def command(t, text, expected):
    mark = len(t.data)
    t.send(text.encode() + b'\r')
    t.wait(expected.encode(), mark)
    t.pump(0.02)
    return screen(t.data, 45, 112)


def run(work, home, extra=()):
    return Terminal(work, home=home, arguments=['--demo', '-C', str(work), *extra], dimensions=(45, 112))


def history_directory(work, home):
    st = work.stat()
    return home / '.mu' / 'demo-sessions' / f'{st.st_dev}-{st.st_ino}'


def history(work, home):
    path = history_directory(work, home) / 'sessions.sqlite3'
    return closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True))


def stored_text(body):
    if isinstance(body, str):
        return body
    reader = zlib.decompressobj()
    text = reader.decompress(body, 262145)
    assert reader.eof and not reader.unused_data and 4096 <= len(text) <= 262144
    return text.decode()


def exit_tui(t):
    t.send(b'/quit\r')
    t.finish()


def disabled():
    """A build without Store has no history shortcuts or historical demo commands."""
    with tempfile.TemporaryDirectory(prefix='mu-nostore-') as tmp:
        work = Path(tmp)
        help_text = subprocess.check_output([BINARY, '--help'], stderr=subprocess.STDOUT)
        assert all(flag not in help_text for flag in (b'--resume', b'--continue', b'/sessions'))
        for args in (['--demo', '-c'], ['--demo', '--resume', '1']):
            t = Terminal(work, arguments=args, ready=False)
            try:
                t.finish(1, initialized=False)
                assert b'Invalid TUI options' in t.data
            finally:
                t.close()
        t = run(work, work)
        try:
            shown = command(t, '/help', '/queue add')
            assert '/sessions' not in shown and '/resume ' not in shown, shown
            shown = command(t, 'recall', 'COMPLETED   Run 1')
            assert 'wait. Commands operate on the current turn.' in shown, shown
            exit_tui(t)
        finally:
            t.close()
        assert not list(work.rglob('*.sqlite3'))


def inspect_and_reconcile(work, home):
    t = run(work, home, ['--resume'])
    try:
        t.wait(b'Saved sessions')
        shown = command(t, '', 'Resume session #1')
        assert 'turns 1-4' in shown, shown
        shown = command(t, '/sessions show 1 4', 'Record 4 of 14')
        assert 'UNIQUE_ONE' in shown and 'UNIQUE_TWO' not in shown, shown
        shown = command(t, '/sessions show 1 11', 'Record 11 of 14')
        assert 'CURRENT_ROOT_RULES' in ''.join(shown.split()), shown
        # A submitted plain task after browsing is an independent session.
        shown = command(t, 'recall', 'COMPLETED   Run 1')
        assert 'No selected historical observation' in shown, shown
        command(t, '/status', 'Saved session #2')
        mark = len(t.data)
        t.send(b'write alpha EXISTING\r')
        t.send(t.approval(2, mark) + b'\r')
        t.wait(b'COMPLETED   Run 2', mark)
        assert (work / 'alpha').read_text() == 'UNIQUE_ONE'
        shown = command(t, '/status', 'Unresolved effect')
        assert 'session #2' in shown and 'turn 2' in shown and 'request 2' in shown, shown
        command(t, '/new', 'New empty session')
        exit_tui(t)
    finally:
        t.close()
    t = run(work, home, ['--continue'])
    try:
        t.wait(b'Resume session #2')
        assert b'Unresolved effect' in t.data
        for prefix in ('!', '!!'):
            command(t, prefix + 'touch forbidden', 'Reconcile pending effects')
            t.send(b'\x15')
            assert not (work / 'forbidden').exists()
        # An unresolved effect blocks new changes before presenting a
        # challenge. Read-only inspection and later manual review are legal.
        shown = command(t, 'read alpha', 'COMPLETED   Run 1')
        assert 'UNIQUE_ONE' in shown, shown
        mark = len(t.data)
        shown = command(t, 'write forbidden blocked', 'Reconcile pending effects')
        assert 'APPROVAL' not in shown and b'APPROVAL' not in t.data[mark:], shown
        t.wait(b'REFUSED   Run 2', mark)
        assert not (work / 'forbidden').exists()
        command(t, '/new', 'New empty session')
        shown = command(t, '/sessions show 3 8', 'Record 8 of 10')
        assert 'local_denied' in shown, shown
        command(t, '/sessions off', 'Reconcile pending effects')
        command(t, '/sessions delete 2', 'Reconcile pending effects')
        command(t, '/sessions review 2 1 2', 'Check session, turn and request')
        command(t, '/sessions review 2 2 2 confirm', 'Preview the matching request')
        command(t, '/sessions review 2 2 2', 'After checking the workspace')
        command(t, '/sessions review 2 2 2 confirm', 'Reconciliation recorded')
        command(t, '/sessions delete 2 confirm', 'Preview the matching session')
        command(t, '/sessions delete 2', 'Delete session #2')
        command(t, '/sessions delete 2 confirm', 'Session deleted')
        command(t, '/sessions delete 3', 'Delete session #3')
        command(t, '/sessions delete 3 confirm', 'Session deleted')
        shown = command(t, '/sessions', 'read alpha')
        assert '#2 ' not in shown and '#3 ' not in shown, shown
        command(t, '/sessions off', 'Saved sessions remain local')
        exit_tui(t)
    finally:
        t.close()


def fences(work, home):
    t = run(work, home)
    try:
        command(t, '/sessions enable', 'plaintext')
        command(t, '/sessions on', 'Session saving enabled')
        command(t, '/resume 1', 'Resume session #1')
        # A model or budget edit invalidates the previous disclosure.
        command(t, '/limits 3 5', 'Limits changed')
        command(t, '/resume send recall', 'open /resume ID before sending')
        t.send(b'\x15')
        command(t, '/resume 1', 'Resume session #1')
        other = run(work, home, ['-c'])
        try:
            command(other, '/resume send recall', 'COMPLETED   Run 1')
            shown = command(t, '/resume send recall', 'Session changed')
            assert 'RUNNING' not in shown and 'COMPLETED   Run' not in shown, shown
            t.send(b'\x15')
            command(t, '/sessions delete 1', 'Delete session #1')
            command(other, 'read beta', 'COMPLETED   Run 2')
            command(t, '/sessions delete 1 confirm', 'Cannot delete')
            shown = command(other, '/status', 'Saved session #1')
            assert '6 turns' in shown and 'In memory    7/128 records' in shown, shown
            exit_tui(other)
        finally:
            other.close()
        command(t, '/resume 1', 'Resume session #1')
        with sqlite3.connect(next(home.rglob('sessions.sqlite3'))) as db:
            db.execute('UPDATE sessions SET expires=1 WHERE id=1')
        db.close()
        shown = command(t, '/resume send recall', 'expired')
        assert 'RUNNING' not in shown and 'UNIQUE_ONE' not in shown, shown
        t.send(b'\x15')
        shown = command(t, '/sessions', 'Expired')
        assert 'read alpha' not in shown, shown
        command(t, '/sessions delete 1', 'Delete session #1')
        command(t, '/sessions delete 1 confirm', 'Session deleted')
        exit_tui(t)
    finally:
        t.close()


def quota(work, home):
    t = run(work, home)
    try:
        for limits in ('9223372036854775808 3 1 0', '1 9223372036854775808 1 0', '1 3 1 120000000000000'):
            command(t, '/sessions enable ' + limits, 'Invalid session quota')
            command(t, '/sessions on', 'Review /sessions enable first')
        command(t, '/sessions enable 1 2 2 0', 'no expiry')
        command(t, '/sessions on', 'Session saving enabled')
        shown = command(t, 'write unexpected NO', 'Session quota reached')
        assert 'APPROVAL' not in shown and not (work / 'unexpected').exists(), shown
        shown = command(t, '/status', 'Saved session #1')
        assert '1 turn    1 record    revision' in shown, shown
        command(t, '/new', 'New empty session')
        command(t, 'read beta', 'Session quota reached')
        shown = command(t, '/status', 'No confirmed saved USER')
        assert 'In memory    1/128 records' in shown, shown
        command(t, '/new', 'New empty session')
        shown = command(t, '/sessions', 'write unexpected')
        assert '#2 ' not in shown and 'interrupted' in shown, shown
        assert '2 MiB' in shown and 'no expiry' in shown, shown
        exit_tui(t)
    finally:
        t.close()


def concurrent_opt_in(home):
    work = home / 'concurrent'
    work.mkdir()
    t, other = run(work, home), run(work, home)
    try:
        command(t, 'user never volunteered', 'COMPLETED   Run 1')
        command(other, '/sessions enable', 'plaintext')
        command(other, '/sessions on', 'Session saving enabled')
        command(other, 'first saved task', 'COMPLETED   Run 1')
        command(t, 'follow-up before review', 'Saving changed')
        t.send(b'\x15')
        command(t, '/new', 'New empty session')
        command(t, 'second\nsaved task', 'COMPLETED   Run 2')
        shown = command(t, '/sessions', 'second saved task')
        assert 'first saved task' in shown and 'user never volunteered' not in shown, shown
        command(other, '/resume 2', 'Resume session #2')
        command(other, '/resume send next from elsewhere', 'COMPLETED   Run 2')
        shown = command(t, 'stale draft', 'Session changed')
        assert composer(shown)[1] == ['stale draft'] and 'Run 3' not in shown, shown
        t.send(b'\x15')
        command(t, '/new', 'New empty session')
        command(t, '/resume 2', 'Resume session #2')
        command(t, '/resume send sync again', 'COMPLETED   Run 3')
        command(other, '/new', 'New empty session')
        command(other, '/sessions off', 'Saving is off')
        shown = command(t, 'after switch', 'Saving changed')
        assert composer(shown)[1] == ['after switch'] and 'Run 4' not in shown, shown
        t.send(b'\x15')
        command(t, '/new', 'New empty session')
        command(t, 'now private', 'COMPLETED   Run 4')
        shown = command(t, '/sessions', 'Saving is off')
        assert 'now private' not in shown and '3 turns' in shown, shown
        shown = command(t, '/resume 2', 'Resume session #2')
        assert 'Saving is off' in shown, shown
        command(other, '/sessions enable', 'plaintext')
        command(other, '/sessions on', 'Session saving enabled')
        command(t, '/resume 2', '/resume send TASK')
        # A writer can make the policy unavailable. Neither an explicit
        # opt-out nor a new task may silently succeed in that case.
        directory = os.open(history_directory(work, home), os.O_RDONLY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            command(other, '/sessions off', 'Session storage unavailable')
            shown = command(other, '/status', 'Session settings')
            assert 'Session storage unavailable' in shown and 'Saving is off' not in shown, shown
            shown = command(other, 'blocked draft', 'Session storage unavailable')
            assert composer(shown)[1] == ['blocked draft'] and 'Run 3' not in shown, shown
            other.send(b'\x15')
        finally:
            os.close(directory)
        command(other, '/sessions off', 'Saved sessions remain local')
        shown = command(t, '/resume send stale', 'Saving changed')
        assert composer(shown)[1] == ['/resume send stale'] and 'Run 5' not in shown, shown
        t.send(b'\x15')
        exit_tui(t)
        exit_tui(other)
    finally:
        t.close()
        other.close()


def concurrent_opt_out(home, browse):
    """Turning off must reach the collection even if this window last saw it off."""
    work = home / ('browse-after-off' if browse else 'submit-after-off')
    work.mkdir()
    owner = run(work, home)
    try:
        command(owner, '/sessions enable', 'plaintext')
        command(owner, '/sessions on', 'Session saving enabled')
        command(owner, '/sessions off', 'Saved sessions remain local')
        peer = run(work, home)
        try:
            command(peer, '/status', 'Session settings')
            command(owner, '/sessions enable', 'plaintext')
            command(owner, '/sessions on', 'Session saving enabled')
            peer.send(b'/sessions off\r')
            frame(peer, 45, 112, lambda s: 'Saved sessions remain local' in s or 'already off' in s)
            with history(work, home) as db:
                assert db.execute('SELECT enabled FROM history').fetchone() == (0,)
            shown = command(peer, '/status', 'Session settings')
            assert 'Saving is off' in shown, shown
            if browse:
                command(peer, '/sessions', 'Saved sessions    Saving is off')
                shown = command(peer, '/status', 'Session settings')
                assert 'Saving is off' in shown, shown
            command(peer, 'private marker', 'COMPLETED   Run 1')
            command(peer, '/new', 'New empty session')
            shown = command(peer, '/sessions', 'No saved sessions')
            assert 'Saving is off' in shown and 'private marker' not in shown, shown
            # The owner last saw "on". A fresh opt-in must still require consent.
            command(owner, '/sessions enable', 'plaintext')
            command(owner, '/sessions on', 'Session saving enabled')
            shown = command(peer, 'draft after change', 'Saving changed')
            assert composer(shown)[1] == ['draft after change'] and 'Run 2' not in shown, shown
            peer.send(b'\x15')
            command(owner, '/sessions off', 'Saved sessions remain local')
            shown = command(peer, '/status', 'Session settings')
            assert 'Saving is off' in shown, shown
            exit_tui(peer)
        finally:
            peer.close()
        exit_tui(owner)
    finally:
        owner.close()
    with history(work, home) as db:
        assert db.execute('SELECT enabled FROM history').fetchone() == (0,)
        assert db.execute('SELECT count(*) FROM records').fetchone() == (0,)


def long_history(home):
    """Keep the latest observation and the following request across restart."""
    work = home / 'long-history'
    work.mkdir()
    (work / 'payload').write_text('x' * 4096)
    (work / 'verdict').write_text('RECALL_ME')
    t = run(work, home)
    try:
        t.command('/sessions enable', 'plaintext')
        t.command('/sessions on', 'Session saving enabled')
        for i in range(1, 13):
            t.command('read payload', f'COMPLETED   Run {i}')
        t.command('read verdict', 'COMPLETED   Run 13')
        t.command('continue later', 'COMPLETED   Run 14')
        exit_tui(t)
    finally:
        t.close()
    (work / 'verdict').write_text('NOW_DIFFERENT')
    t = run(work, home)
    try:
        command(t, '/resume 1 2 14', 'History exceeds')
        shown = command(t, '/resume 1 14 14', 'Selected turns 14-14')
        assert 'RECALL_ME' not in shown, shown
        command(t, '/status', 'Session settings')
        # The heading can arrive several PTY reads before the end of the attachment.
        t.send(b'/resume 1\r')
        shown = frame(t, 45, 112, lambda s: 'Selected turns 13-14' in s and '"terminal"}]}' in s)
        assert 'Selected turns 13-14' in shown and '12 turns omitted except original task' in shown, shown
        assert 'RECALL_ME' in shown and 'NOW_DIFFERENT' not in shown, shown
        assert 'RUNNING' not in shown and 'COMPLETED   Run' not in shown, shown
        result = command(t, '/resume send recall', 'COMPLETED   Run 1')
        assert 'RECALL_ME' in result and 'NOW_DIFFERENT' not in result, result
        with history(work, home) as db:
            assert dict(db.execute('SELECT kind,count(*) FROM attempts GROUP BY kind')) == {'read': 13, 'model': 28}
            body, = db.execute("SELECT body FROM records WHERE kind='user' ORDER BY run DESC LIMIT 1").fetchone()
            attachment, = json.loads(stored_text(body))['handoff']
            encoded = json.dumps(attachment, separators=(',', ':'))
            assert f'{len(encoded.encode())} / 98304 bytes' in shown, shown
            # screen() strips the trailing blanks of each physical row.
            width = 112 - 3 - 1
            rows = [('   ' + encoded[i:i + width]).rstrip() for i in range(0, len(encoded), width)]
            assert '\n'.join(rows) in shown, shown
            assert [(r['turn'], r['body']) for r in attachment['records'] if r['kind'] == 'user'] == [
                (1, 'read payload'), (13, 'read verdict'), (14, 'continue later')]
        # Historical verification does not establish the current file contents.
        result = command(t, 'read verdict', 'COMPLETED   Run 2')
        assert 'NOW_DIFFERENT' in result, result
        exit_tui(t)
    finally:
        t.close()


def historical_guidance(home):
    work = home / 'historical-guidance'
    sub = work / 'sub'
    sub.mkdir(parents=True)
    (work / 'AGENTS.md').write_text('OLD_ROOT')
    (sub / 'AGENTS.md').write_text('OLD_DIRECTORY')
    (sub / 'fact').write_text('evidence')
    t = run(work, home)
    try:
        t.command('/sessions enable', 'plaintext')
        t.command('/sessions on', 'Session saving enabled')
        t.command('read sub/fact', 'COMPLETED   Run 1')
        exit_tui(t)
    finally:
        t.close()
    (work / 'AGENTS.md').write_text('CURRENT_ROOT')
    (sub / 'AGENTS.md').write_text('CURRENT_DIRECTORY')
    t = run(work, home)
    try:
        shown = command(t, '/resume 1', 'old rules or skills')
        assert 'OLD_DIRECTORY' in shown and 'OLD_ROOT' not in shown
        shown = command(t, '/resume send write sub/result bad', 'REFUSED   Run 1')
        assert 'yes 1:' not in shown and not (sub / 'result').exists()
        exit_tui(t)
    finally:
        t.close()
    with history(work, home) as db:
        body, = db.execute("SELECT body FROM records WHERE kind='user' ORDER BY run DESC LIMIT 1").fetchone()
        envelope = json.loads(stored_text(body))
        assert envelope['workspace_rules']['content'] == 'CURRENT_ROOT'
        assert 'OLD_DIRECTORY' in json.dumps(envelope['handoff']) and 'OLD_ROOT' not in stored_text(body)


def directory_rules(work, home):
    checkout = home / 'checkout'
    checkout.mkdir()
    (checkout / '.git').write_text('gitdir: elsewhere')
    for where, reason in ((work, 'outside the workspace'), (checkout, 'outside a Git checkout')):
        t = run(work, where)
        try:
            command(t, '/sessions enable', 'plaintext')
            command(t, '/sessions on', reason)
            assert not (where / '.mu').exists()
            command(t, 'recall', 'COMPLETED   Run 1')
            exit_tui(t)
        finally:
            t.close()
    linked = home / 'linked'
    linked.mkdir()
    (linked / '.mu').symlink_to(checkout, target_is_directory=True)
    t = run(work, linked)
    try:
        command(t, '/sessions enable', 'plaintext')
        command(t, '/sessions on', 'Unsafe or inaccessible')
        assert not (checkout / 'demo-sessions').exists()
        exit_tui(t)
    finally:
        t.close()


def repeated_resume(home):
    """The original 1 MiB fixture must survive more than nine large handoffs."""
    work = home / 'repeated-resume'
    work.mkdir()
    (work / 'payload').write_text('x' * 4096)
    (work / 'fact').write_text('VERIFY_MARK')
    t = run(work, home)
    try:
        t.command('/sessions enable 50 20000 1 30', 'plaintext')
        t.command('/sessions on', 'Session saving enabled')
        for i in range(1, 9):
            t.command('read payload', f'COMPLETED   Run {i}')
        t.command('read fact', 'COMPLETED   Run 9')
        for i in range(10, 22):
            t.command('/resume 1', 'Resume session #1')
            t.command('/resume send continue later', f'COMPLETED   Run {i}')
        exit_tui(t)
    finally:
        t.close()
    with history(work, home) as db:
        assert db.execute('PRAGMA user_version').fetchone() == (2,)
        assert dict(db.execute('SELECT kind,count(*) FROM attempts GROUP BY kind')) == {'read': 9, 'model': 30}
        packed = db.execute("SELECT kind,body FROM records WHERE typeof(body)='blob' ORDER BY idx").fetchall()
        assert len(packed) == 12
        for turn, (kind, raw) in enumerate(packed, 10):
            text = stored_text(raw)
            assert kind == 'user' and len(raw) < len(text.encode()) and text.count('mu_session_history') == 1
            prior, = json.loads(text)['handoff']
            assert prior['turns'] == turn - 1 and 'VERIFY_MARK' in text
    t = run(work, home)
    try:
        t.command('/resume 1', 'Resume session #1')
        t.command('/resume send recall', 'VERIFY_MARK')
        exit_tui(t)
    finally:
        t.close()


def picker(home):
    work = home / 'picker'
    work.mkdir()
    t = run(work, home)
    try:
        command(t, '/sessions enable', 'plaintext')
        t.send(b'\x1b')
        frame(t, 45, 112, lambda s: 'plaintext' not in s and 'Offline demo' in s)
        command(t, '/sessions on', 'Review /sessions enable first')
        command(t, '/sessions enable', 'plaintext')
        command(t, '/sessions on', 'Session saving enabled')
        for index in range(1, 10):
            command(t, 'topic ' + str(index), 'COMPLETED   Run ' + str(index))
            command(t, '/new', 'New empty session')
        exit_tui(t)
    finally:
        t.close()
    t = Terminal(work, home=home, arguments=['--demo', '--resume'], dimensions=(24, 80))
    try:
        shown = frame(t, 24, 80, lambda s: 'Enter preview' in s)
        assert 'Selected #9' in shown and 'topic 9' in shown, shown
        for key, number in [(b'\x1b[A', 2), (b'\x1b[C', 1), (b'\x1b[D', 9), (b'\x1b[B', 8)]:
            t.send(key)
            frame(t, 24, 80, lambda s: 'Selected #' + str(number) in s)
        t.send(b'\r')
        shown = frame(t, 24, 80, lambda s: 'Resume session #8' in s and 'Goal    topic 8' in s)
        assert 'topic 9' not in shown, shown
        t.send(b'\r')
        frame(t, 24, 80, lambda s: composer(s)[1] == ['/resume send'])
        t.send(b'\x1b')
        frame(t, 24, 80, lambda s: 'Resume session' not in s and 'Offline demo' in s)
        assert b'RUNNING' not in t.data
        exit_tui(t)
    finally:
        t.close()


def continuation_inputs(home):
    """A new instance must not consume a pending report or queued follow-up."""
    from tui_shell import run as shell_run
    work = home / 'inputs'
    work.mkdir()
    (work / 'note').write_text('SAVED_OBSERVATION')
    t = run(work, home)
    try:
        command(t, '/sessions enable', 'plaintext')
        command(t, '/sessions on', 'Session saving enabled')
        command(t, 'read note', 'COMPLETED   Run 1')
        shell_run(t, '!printf "PRIVATE_%s" REPORT', b'PRIVATE_REPORT')
        command(t, '/resume 1', 'Resume session #1')
        shown = command(t, '/resume send recall', 'Clear the pending shell report')
        assert composer(shown)[1] == ['/resume send recall'] and 'Run 2' not in shown, shown
        t.send(b'\x15')
        command(t, '/shell clear', 'Local shell history cleared')
        t.send(b'/queue add QUEUED_ONLY\r/resume 1\r')
        frame(t, 45, 112, lambda s: 'Resume session #1' in s and 'Q1/4 paused' in s)
        shown = command(t, '/resume send recall', 'COMPLETED   Run 2')
        assert 'SAVED_OBSERVATION' in shown and 'Q1/4 paused' in shown, shown
        command(t, '/queue', 'QUEUED_ONLY')
        assert b'RUNNING   Run 3' not in t.data
        exit_tui(t)
    finally:
        t.close()
    with history(work, home) as db:
        assert db.execute('SELECT turns FROM sessions').fetchall() == [(2,)]
        for body, in db.execute('SELECT body FROM records'):
            text = stored_text(body)
            assert 'PRIVATE_' not in text and 'QUEUED_ONLY' not in text


def provider_budget():
    """The link-time production fixture asserts HTTP attempt limits and wire contents."""
    from tui_login import prompt, returned
    with tempfile.TemporaryDirectory(prefix='mu-history-budget-') as tmp:
        home = Path(tmp)
        root = home / 'project'
        root.mkdir()
        flags = ['--model', 'gpt-6.3-astra', '--reasoning-effort', 'high', '--requests', '1']
        t = Terminal(root, home=home, arguments=flags, dimensions=(45, 112))
        try:
            prompt(t)
            returned(t, b'Signed in to Codex')
            command(t, '/sessions enable', 'plaintext')
            command(t, '/sessions on', 'Session saving enabled')
            command(t, 'check fixture', 'COMPLETED   Run 1')
            shown = command(t, '/status', '1/1 this session')
            assert '0 remaining' in shown and 'In 1200' in shown and 'Out 50' in shown, shown
            command(t, '/resume 1', 'Resume session #1')
            command(t, 'check fixture', 'Request limit reached')
            t.send(b'\x15')
            command(t, '/resume 1', 'Resume session #1')
            command(t, '/resume send reuse fixture', 'Use /resume add N')
            t.send(b'\x15')
            command(t, '/resume add 1', 'Additional requests proposed')
            shown = command(t, '/resume send reuse fixture', 'COMPLETED   Run 2')
            assert 'Included selected session history' in shown, shown
            shown = command(t, '/status', 'Saved session #1')
            assert 'In 2400' in shown and 'Out 100' in shown and '1/1 this session' in shown, shown
            exit_tui(t)
        finally:
            t.close()
        # A persisted project can be browsed without access to any login.
        (home / '.mu' / 'codex.json').unlink()
        t = Terminal(root, home=home, arguments=['-c'], dimensions=(45, 112))
        try:
            t.wait(b'Resume session #1')
            assert b'RUNNING' not in t.data and b'check fixture' in t.data
            assert b'TEST-CODE' not in t.data and b'refresh+one' not in t.data
            exit_tui(t)
        finally:
            t.close()
        with sqlite3.connect(next(home.rglob('sessions.sqlite3'))) as db:
            assert db.execute('SELECT turns FROM sessions').fetchall() == [(2,)]
            assert db.execute("SELECT count(*) FROM attempts WHERE kind='model'").fetchone() == (2,)
            assert db.execute('SELECT granted,charged,http,held FROM task_state').fetchone() == (2, 2, 2, 0)
            for body, in db.execute('SELECT body FROM records'):
                assert all(value not in stored_text(body) for value in ('TEST-CODE', 'refresh+one', 'e30.ey'))
        db.close()


def snapshots(home):
    work = home / 'receipt-test'
    work.mkdir()
    (work / 'ref').write_bytes(b'only-local')
    (work / 'actual').write_bytes(b'only-local')
    t = run(work, home, ['--save-snapshots'])
    try:
        command(t, '/sessions enable', 'preimages saved')
        command(t, '/sessions on', 'Session saving enabled')
        command(t, 'start', 'COMPLETED   Run 1')
        command(t, '/check actual ref', 'snapshot=PASS')
        exit_tui(t)
    finally:
        t.close()
    with history(work, home) as db:
        assert db.execute("SELECT count(*) FROM records WHERE instr(body, 'only-local')").fetchone() == (0,)
        assert b'only-local' in db.execute('SELECT snapshot FROM task_state').fetchone()[0]
    t = run(work, home, ['--save-snapshots'])
    try:
        shown = command(t, '/resume 1', 'snapshot=PASS')
        assert shown.index('snapshot=PASS') < shown.index('Exact historical attachment')
        (work / 'actual').write_bytes(b'drift')
        command(t, '/resume 1', 'snapshot=UNKNOWN')
        command(t, '/resume send verify', 'COMPLETED   Run 1')
        shown = command(t, '/checks', 'history=PASS')
        assert 'snapshot=UNKNOWN' in shown and 'drift=yes' in shown
        with history(work, home) as db:
            body, = db.execute("SELECT body FROM records WHERE kind='user' ORDER BY run DESC LIMIT 1").fetchone()
            sent = stored_text(body)
            assert 'handoff' in sent and 'only-local' not in sent and 'snapshot=' not in sent
        command(t, '/check actual ref', 'snapshot=FAIL')
        command(t, '/new', 'New empty session')
        command(t, '/sessions delete 1', 'delete 1 confirm')
        command(t, '/sessions delete 1 confirm', 'deleted')
        exit_tui(t)
    finally:
        t.close()
    with history(work, home) as db:
        assert not db.execute('SELECT * FROM task_state').fetchall()


def main():
    with tempfile.TemporaryDirectory(prefix='mu-history-') as tmp:
        work, home = Path(tmp) / "work", Path(tmp) / "home"
        work.mkdir()
        home.mkdir()
        (work / 'alpha').write_text('UNIQUE_ONE')
        (work / 'beta').write_text('UNIQUE_TWO')
        for args in (['--resume', '0'], ['--resume', 'bogus'], ['-c', '--continue'], ['--resume', '1', '-c']):
            bad = Terminal(work, home=home, extra=args, ready=False)
            try:
                bad.finish(1, initialized=False)
                assert b'READY' not in bad.data and not (home / '.mu').exists()
            finally:
                bad.close()
        t = run(work, home)
        try:
            command(t, '/sessions', 'Saving is off')
            command(t, '/sessions off', 'already off')
            assert not (home / '.mu').exists()
            command(t, '/sessions enable', 'plaintext')
            assert not (home / '.mu').exists()
            command(t, '/sessions on', 'Session saving enabled')
            command(t, 'read alpha', 'COMPLETED   Run 1')
            command(t, 'read beta', 'COMPLETED   Run 2')
            shown = command(t, '/status', 'Saved session #1')
            assert '2 turns' in shown and '10 records' in shown, shown
            exit_tui(t)
        finally:
            t.close()
        t = run(work, home)
        try:
            shown = command(t, '/sessions', 'read alpha')
            assert '2 turns' in shown and 'UNIQUE_ONE' not in shown, shown
            assert 'Enter preview' in shown and 'Enter send' not in shown, shown
            assert '64 MiB' in shown and '30 days' in shown, shown
            assert 'RUNNING' not in shown
            exit_tui(t)
        finally:
            t.close()
        (work / 'beta').write_text('DIFFERENT_NOW')
        (work / 'AGENTS.md').write_text('CURRENT_ROOT_RULES')
        t = run(work, home, ['-c'])
        try:
            t.wait(b'Resume session #1')
            shown = frame(t, 45, 112, lambda s: 'UNIQUE_TWO' in s)
            assert 'turns 1-2' in shown and 'UNIQUE_TWO' in shown, shown
            assert 'Goal    read alpha' in shown and 'read_file    ok' in shown, shown
            assert 'no HTTP' in shown and 'Enter send' not in shown, shown
            assert 'RUNNING' not in shown and 'DIFFERENT_NOW' not in shown, shown
            shown = command(t, '/resume send recall', 'COMPLETED   Run 1')
            assert 'UNIQUE_TWO' in shown and 'DIFFERENT_NOW' not in shown, shown
            assert 'Included selected session history' in shown, shown
            shown = command(t, '/status', 'Saved session #1')
            assert '3 turns' in shown and '12 records' in shown, shown
            exit_tui(t)
        finally:
            t.close()
        t = run(work, home, ['--resume', '1'])
        try:
            t.wait(b'Resume session #1')
            shown = frame(t, 45, 112, lambda s: 'mu_session_history' in s)
            assert 'turns 1-3' in shown and 'CURRENT_ROOT_RULES' not in shown, shown
            assert shown.count('mu_session_history') == 1, shown
            shown = command(t, '/resume 1 1 1', 'turns 1-1')
            assert 'UNIQUE_ONE' in shown and 'UNIQUE_TWO' not in shown, shown
            shown = command(t, '/resume send recall', 'COMPLETED   Run 1')
            assert 'UNIQUE_ONE' in shown and 'UNIQUE_TWO' not in shown, shown
            shown = command(t, '/status', 'Saved session #1')
            assert '4 turns' in shown and '14 records' in shown, shown
            exit_tui(t)
        finally:
            t.close()
        inspect_and_reconcile(work, home)
        fences(work, home)
        assert len(list(home.rglob('sessions.sqlite3'))) == 1
        assert not list(work.rglob('*.sqlite3'))
        different = home / 'another-workspace'
        different.mkdir()
        quota(different, home)
        concurrent_opt_in(home)
        concurrent_opt_out(home, False)
        concurrent_opt_out(home, True)
        long_history(home)
        repeated_resume(home)
        picker(home)
        continuation_inputs(home)
        snapshots(home)
        historical_guidance(home)
        directory_rules(work, home)
    print('tui_history: opt-in, durable turns and local browsing passed')


if __name__ == '__main__':
    if '--disabled' in sys.argv:
        disabled()
    elif '--provider' in sys.argv:
        provider_budget()
    else:
        main()
