#!/usr/bin/env python3
"""Only explicit acceptance and subsequent start can depart from read-only planning."""
from pathlib import Path
import json
import sys
import tempfile
sys.dont_write_bytecode = True
from tui_history import history, stored_text
from tui_layout import frame
from tui_pty import Terminal


def send(t, command, *marks):
    t.send(command.encode() + b'\r')
    return frame(t, 43, 106, lambda s: all(mark in s for mark in marks))


def open_ui(work, home):
    return Terminal(work, arguments=['--demo', '--jobs'], home=home, dimensions=(43, 106))


def start(t, run_id, expanded):
    mark = len(t.data)
    t.send(b"/plan start\r")
    answer = t.approval(run_id, mark)
    shown = frame(t, 43, 106, lambda s: "Approve exactly" in s)
    assert ("Beyond the listed plan scope" in shown) == expanded, shown
    t.send(answer + b"\r")
    t.wait(f"COMPLETED   Run {run_id}".encode(), mark)


def phases(work, home, saved):
    t = open_ui(work, home)
    try:
        if saved:
            t.command('/sessions enable', 'plaintext')
            t.command('/sessions on', 'Session saving enabled')
        send(t, '/plan write x changed', 'Plan revision 1', 'read-only', '/plan accept')
        assert not (work/'x').exists()
        t.command('!!touch bypass', 'Plan mode is read-only')
        t.command('/jobs start touch bypass', 'Plan mode is read-only')
        t.command('/plan start', 'accept first')
        send(t, '/plan accept', 'Plan revision 1', 'accepted locally', '/plan start')
        assert not (work/'x').exists() and not (work/'bypass').exists()
        if saved:
            with history(work, home) as db:
                assert db.execute("SELECT count(*) FROM records WHERE kind='user'").fetchone() == (1,)
        send(t, '/plan revise investigate risks', 'Plan revision 2', 'read-only', 'investigate risks')
        t.command('/plan start', 'accept first')
        send(t, '/plan accept', 'Plan revision 2', 'accepted locally', '/plan start')
        start(t, 3, True)
        assert (work/'x').read_text() == 'changed'
        send(t, '/plan', 'Plan revision 2', 'execution started')
        t.command('/new', 'New empty session')
        send(t, '/plan read x', 'Read succeeded. File may still change.', 'Plan revision 1')
        t.command('/plan discard', 'New empty session')
        send(t, '/plan write y other', 'Plan revision 1', 'read-only', 'write y other')
        send(t, '/plan accept', 'Plan revision 1', 'accepted locally')
        start(t, 6, False)
        assert (work/'y').read_text() == 'other'
        t.send(b'/quit\r')
        t.finish()
    finally:
        t.close()
    if saved:
        with history(work, home) as db:
            users = [json.loads(stored_text(row[0])) for row in db.execute(
                "SELECT body FROM records WHERE kind='user' ORDER BY run")]
            assert len(users) == 6
            assert users[0]["plan"] == users[1]["plan"] == {"mode":"propose"}
            approved = users[2]["plan"]
            assert approved["mode"] == "execute" and approved["revision"] == 2
            assert approved["goal"] == users[0]["task"] and approved["proposal"]["steps"] == ["investigate risks"]
            assert db.execute('SELECT planning FROM task_state ORDER BY task').fetchall() == [(0,), (1,), (0,)]


def restart(work, home):
    t = open_ui(work, home)
    try:
        t.command('/sessions enable', 'plaintext')
        t.command('/sessions on', 'Session saving enabled')
        send(t, '/plan write z selected', 'Plan revision 1', 'read-only')
        send(t, '/plan accept', 'accepted locally')
        t.send(b'/quit\r')
        t.finish()
    finally:
        t.close()
    t = open_ui(work, home)
    try:
        t.command('/resume 1', 'Read-only plan revision 1')
        send(t, '/resume send verify again', 'Plan revision 2', 'read-only', 'write z selected')
        t.command('/plan start', 'accept first')
        assert not (work/'z').exists()
        send(t, '/plan accept', 'accepted locally', 'Plan revision 2')
        start(t, 2, True)
        assert (work/'z').read_text() == 'selected'
        t.send(b'/quit\r')
        t.finish()
    finally:
        t.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="mu-plan-") as tmp:
        home = Path(tmp).resolve()
        work = home / "work"
        work.mkdir()
        phases(work, home, "--saved" in sys.argv)
        if "--saved" in sys.argv:
            other = home / "restart"
            other.mkdir()
            restart(other, home)
    print("plan passed")
