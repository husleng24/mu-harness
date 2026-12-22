"""Force fragmented status repaint reads; preserve all production PTY assertions."""
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(sys.argv[3]).resolve()))
import tui_login

original_frame = tui_login.frame
pieces = []


def fragmented_frame(term, rows, cols, predicate):
    if rows != 42 or "HTTP attempts: 2/2" not in predicate.__code__.co_consts:
        return original_frame(term, rows, cols, predicate)
    original_pump = term.pump

    def pump(timeout=0.02):
        original_read = os.read

        def read(fd, size):
            value = original_read(fd, min(size, 64))
            pieces.append(len(value))
            return value

        os.read = read
        try:
            original_pump(timeout)
        finally:
            os.read = original_read

    term.pump = pump
    try:
        return original_frame(term, rows, cols, predicate)
    finally:
        term.pump = original_pump


tui_login.frame = fragmented_frame
with tempfile.TemporaryDirectory(prefix="mu-status-fragment-") as temporary:
    tui_login.exercise(Path(temporary), str(Path(sys.argv[2]).resolve()), True)
assert len(pieces) > 1 and max(pieces) <= 64, pieces
print("Fragmented status repaint: all original PTY assertions passed")
