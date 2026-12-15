#!/usr/bin/env python3
"""Exercise Darwin's terminal interrupt and process-stop paths offline."""
import os
import signal
import sys
import tempfile
import termios
from pathlib import Path

sys.dont_write_bytecode = True
from tui_pty import Terminal


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory).resolve()
    for sig in (None, signal.SIGINT, signal.SIGTERM):
        term = Terminal(root, arguments=[])
        try:
            term.send(b'/login\r')
            term.wait(b'Device code')
            term.send(b'\r')
            term.wait(b'Enter device code: TEST-CODE')
            flags = termios.tcgetattr(term.slave)[3]
            assert flags & termios.ICANON and flags & termios.ISIG and not flags & termios.ECHO
            if sig is None:
                term.send(b'\x03')
                term.wait(b'authentication cancelled')
                assert not termios.tcgetattr(term.slave)[3] & (termios.ICANON | termios.ISIG | termios.ECHO)
                term.send(b'/quit\r')
                term.finish()
            else:
                os.kill(term.pid, sig)
                term.finish(130)
            assert not (root / '.mu' / 'codex.json').exists()
        finally:
            term.close()
