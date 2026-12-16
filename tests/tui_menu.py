#!/usr/bin/env python3
"""Exercise slash selection in the real terminal without running a provider."""
import sys
import tempfile
from pathlib import Path
sys.dont_write_bytecode = True
from tui_layout import frame
from tui_pty import Terminal
from tui_session import composer


def commands(workspace):
    term = Terminal(workspace, dimensions=(24, 80))

    def visible(test):
        return frame(term, 24, 80, test)

    try:
        term.send(b'/')
        page = visible(lambda s: '▸ /help' in s and 'Tab' in s.splitlines()[-1])
        assert 'Commands' in page and '/model' in page and '/permissions' in page
        assert composer(page)[1] == ['/'] and 'Esc' in page.splitlines()[-1]
        term.send(b'\x1b[B')
        visible(lambda s: '▸ /model' in s and composer(s)[1] == ['/'])
        term.send(b'\x1b[A\x1b[A')
        visible(lambda s: '▸ /quit' in s)
        term.send(b'\r')
        visible(lambda s: composer(s)[1] == ['/quit'] and '▸ ' not in s)
        assert term.status is None
        term.send(b'\x15/st')
        page = visible(lambda s: '▸ /status' in s)
        assert '▸ /help' not in page and 'Effective configuration' not in page
        term.send(b'\r')
        page = visible(lambda s: composer(s)[1] == ['/status'] and '▸ ' not in s)
        assert 'Effective configuration' not in page
        term.send(b'\r')
        visible(lambda s: 'Effective configuration' in s)
        term.send(b'/tools ')
        page = visible(lambda s: '▸ /tools compact' in s)
        assert '/tools raw' in page and '/tools full' in page
        term.send(b'\x1b[B\t')
        visible(lambda s: composer(s)[1] == ['/tools full'] and 'Tools: compact' in s)
        term.send(b'\r')
        visible(lambda s: 'Tools: full' in s)
        term.send(b'/permissions write off\r')
        visible(lambda s: 'write: off' in s and 'Permissions updated' in s)
        term.send(b'/per')
        visible(lambda s: '▸ /permissions' in s)
        term.send(b'\x1b')
        visible(lambda s: '▸ ' not in s and composer(s)[1] == ['/per'])
        term.send(b'missions w')
        visible(lambda s: '▸ /permissions write on' in s and '/permissions write off' in s)
        term.send(b'\t')
        visible(lambda s: composer(s)[1] == ['/permissions write on'] and '▸ ' not in s)
        term.send(b'\x15/permissions\r')
        visible(lambda s: 'Review workspace' in s and 'write: off' in s)
        term.send(b'/queue a\t')
        page = visible(lambda s: composer(s)[1] == ['/queue add'])
        assert '▸ ' not in page, page
        term.send(b'\r')
        term.wait(b'Queue requires an active/continuable session')
        term.send(b'\x15/no-such')
        visible(lambda s: composer(s)[1] == ['/no-such'] and '▸ ' not in s)
        term.send(b'\r')
        term.wait(b'Unknown slash command')
        term.send(b'not /st')
        visible(lambda s: composer(s)[1] == ['not /st'] and '▸ ' not in s)
        term.send(b'\x15/st\x1b[D')
        visible(lambda s: composer(s)[1] == ['/st'] and '▸ ' not in s)
        term.send(b'\x1b[C')
        visible(lambda s: '▸ /status' in s)
        term.send(b'\n/sta')
        visible(lambda s: composer(s)[1] == ['/st', '/sta'] and '▸ ' not in s)
        term.send(b'\x15\x1b[200~/quit\r\x1b[201~')
        visible(lambda s: composer(s)[1] == ['/quit', ''] and '▸ ' not in s)
        assert b'RUNNING' not in term.data
        term.send(b'\x15/quit\r'); term.finish()
    finally:
        term.close()


def narrow(workspace):
    term = Terminal(workspace, extra=['--allow-write'], dimensions=(10, 40), no_color=True)
    try:
        term.send(b'/')
        page = frame(term, 10, 40, lambda s: '▸ /help' in s and 'Esc' in s.splitlines()[-1])
        assert 'READY' in composer(page)[0] and composer(page)[1] == ['/']
        term.send(b'\x1b[A')
        frame(term, 10, 40, lambda s: '▸ /quit' in s)
        mark = len(term.data)
        term.resize(24, 80); term.wait(b'\x1b[2J', mark)
        frame(term, 24, 80, lambda s: '▸ /quit' in s and composer(s)[1] == ['/'])
        term.send(b'\x15write guarded BLOCKED\r'); term.approval()
        term.send(b'/')
        page = frame(term, 24, 80, lambda s: composer(s)[1] == ['/'])
        assert 'APPROVAL' in composer(page)[0] and '▸ ' not in page and 'Enter denies' in page
        term.send(b'\x15@docs/\t')
        page = frame(term, 24, 80, lambda s: '@docs/' in s)
        assert 'APPROVAL' in composer(page)[0] and 'Paths' not in page and '▸ ' not in page
        term.send(b'\r'); term.wait(b'REFUSED')
        assert not (workspace / 'guarded').exists()
        term.send(b'\x04'); term.finish()
    finally:
        term.close()


def paths(workspace):
    root = workspace / "docs"
    root.mkdir()
    (workspace / "my @src").mkdir()
    (workspace / "my @src/a.c").touch()
    (workspace / "src").mkdir()
    (workspace / "src/b.c").touch()
    # The escaped menu labels can exceed the path's original byte limit.
    component = "d" + "\u0301" * 100
    if sys.platform == "darwin":
        # APFS rejects a run of 100 combining marks. Keep all 100 marks
        # and the same escaping and insertion assertions in shorter runs.
        component = ("d" + "\u0301" * 20) * 5
    (workspace / component).mkdir()
    for suffix in ("A", "B"):
        (workspace / component / (component + suffix)).touch()
    (root / "会计 甲.md").write_text("NEVER_LOAD")
    (root / "会计 乙.md").write_text("NEVER_LOAD")
    (root / "bad\x1b[2J").touch()
    (root / "ok-link").symlink_to("会计 乙.md")
    (root / ".hidden").touch()
    (root / ("L" * 200 + "尾")).touch()
    for last in ("甲", "乙"):
        (root / ("文件" * 40 + last)).touch()
    for i in range(132):
        (root / f"item-{i:03}").touch()
    term = Terminal(workspace, dimensions=(10, 40), no_color=True)
    try:
        term.send("核对 @do\t".encode())
        frame(term, 10, 40, lambda s: composer(s)[1] == ["核对 @docs/"])
        term.send("会\t".encode())
        page = frame(term, 10, 40, lambda s: "▸ docs/会计 乙.md" in s)
        assert "Paths" in page and "NEVER_LOAD" not in page
        term.send(b"\x1b[B\r")
        frame(term, 10, 40, lambda s: composer(s)[1] == ["核对 @docs/会计 甲.md"] and "▸ " not in s)
        assert b"RUNNING" not in term.data
        term.send(b"\x15@docs/L\t")
        frame(term, 10, 40, lambda s: "尾" in s and "READY" in s)
        term.send("\x15@docs/文\t".encode())
        frame(term, 10, 40, lambda s: "▸ …" in s and "文件甲" in s and "文件乙" in s)
        term.send(b"\x15@docs/item\t")
        frame(term, 10, 40, lambda s: "Paths (partial)" in s and "1/128" in s)
        term.send(b"\x1b[B\t")
        frame(term, 10, 40, lambda s: composer(s)[1] == ["@docs/item-001"])
        term.send(b"\x15@docs/bad\t")
        term.wait(b"No insertable path")
        assert b"bad\x1b[2J" not in term.data
        term.send(b"\x15@docs/ok\t")
        term.wait(b"No matching paths")
        term.send(b"\x15@../d\t")
        term.wait(b"Invalid path prefix")
        mark = len(term.data)
        term.send(b"\x15@my\t")
        term.wait(b"No insertable path", mark)
        assert b"@my @src/" not in term.data[mark:]
        term.send(("\x15@" + component + "/\t").encode())
        frame(term, 10, 40, lambda s: "\\u0301A" in s and "\\u0301B" in s and "▸ …" in s)
        term.send(b"\x1b[B\t")
        frame(term, 10, 40, lambda s: composer(s)[1] == ["@" + component + "/" + component + "B"])
        term.send(b"\x15/permissions none\r")
        term.wait(b"Permissions updated")
        term.send(b"@do\t")
        term.wait(b"Path completion needs read")
        assert b"NEVER_LOAD" not in term.data and b"RUNNING" not in term.data
        term.send(b"\x04")
        term.finish()
    finally:
        term.close()


def running(workspace):
    term = Terminal(workspace, extra=['--allow-exec'], dimensions=(24, 80))
    try:
        term.send(b'wait\r'); term.send(term.approval() + b'\r')
        term.sleep_child()
        term.send(b'/')
        page = frame(term, 24, 80, lambda s: '▸ /help' in s)
        assert 'RUNNING' in composer(page)[0] and 'Ctrl-C cancel' in page
        term.send(b'\x1b')
        frame(term, 24, 80, lambda s: '▸ ' not in s and 'RUNNING' in composer(s)[0] and composer(s)[1] == ['/'])
        term.send(b'st')
        frame(term, 24, 80, lambda s: '▸ /status' in s)
        term.send(b'\x03'); term.wait(b'side effects may remain')
        term.send(b'\x04'); term.finish()
    finally:
        term.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='mu-slash-pty-') as root:
        commands(Path(root))
        narrow(Path(root))
        running(Path(root))
        paths(Path(root))
    print('tui_menu: live filtering, navigation, no implicit execution, resize and approval isolation passed')
