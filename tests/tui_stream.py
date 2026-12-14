#!/usr/bin/env python3
"""Hold an injected transport open until the real terminal shows its preview."""
import sys
import tempfile
from pathlib import Path
sys.dont_write_bytecode = True
from tui_layout import frame
from tui_login import prompt, returned
from tui_pty import Terminal


def exercise(home):
    root = home / "stream"
    root.mkdir()
    release = root / "release"
    term = Terminal(root, home=home, arguments=["--model", "gpt-6.3-astra"], no_color=True)
    try:
        prompt(term)
        returned(term, b'Signed in to Codex')
        for task in ("OK", "MISMATCH", "NEXT", "BURST", "DROP", "LIMIT", "CANCEL"):
            if release.exists():
                release.unlink()
            mark = len(term.data)
            if task != "NEXT":
                term.send(b'/new\r')
            term.send(f'STREAM-{task}\r'.encode())
            term.wait(b'Live preview', mark)
            label = '暂存' if task == "MISMATCH" else '公开'
            text = frame(term, 30, 100, lambda s: 'Live preview' in s and label + '\\x1b[2J' in s)
            assert text.count('FINISHED') == int(task == "NEXT") and 'Approve exactly' not in text
            if task == "BURST":
                frame(term, 30, 100, lambda s: 'Live preview' in s and s.count('z') == 512)
                mark = len(term.data)
                term.resize(10, 40)
                term.wait(b'\x1b[2J', mark)
                narrow = frame(term, 10, 40, lambda s: 'zzzzzz' in s and 'PREVIEW   Run 4:1' in s)
                assert 'Live preview' not in narrow, narrow
                mark = len(term.data)
                term.resize(30, 100)
                term.wait(b'\x1b[2J', mark)
            if task == "CANCEL":
                term.send(b'\x1b')
            else:
                release.touch()
            if task in ("OK", "BURST", "MISMATCH", "NEXT"):
                text = frame(term, 30, 100, lambda s: 'COMPLETED' in s and 'FINISHED' in s)
                count = 1 + int(task == "NEXT")
                assert text.count('公开\\x1b[2J') == text.count('公开') == count
                assert text.count('FINISHED') == count and '暂存' not in text
                assert text.count('z') == (512 if task == "BURST" else 0)
                assert 'Live preview' not in text and ('Preview incomplete' in text) == (task == "MISMATCH")
            else:
                ending = 'CANCELLED' if task == "CANCEL" else 'MODEL FAILURE'
                text = frame(term, 30, 100, lambda s: ending in s and 'Preview incomplete' in s)
                assert '公开' not in text and 'FINISHED' not in text
                if task == "LIMIT":
                    assert 'exceeds byte capacity' in text
            assert b'PRIVATE_REASON' not in term.data and b'PRIVATE_ARG' not in term.data
            assert '公开\x1b[2J'.encode() not in term.data
        term.send(b'\x04'); term.finish()
    finally:
        term.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='mu-stream-') as root:
        exercise(Path(root))
    print('tui_stream: provisional-only text, terminal replacement, transport failure and cancellation passed')
