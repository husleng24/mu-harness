"""Real TUI with isolated PTY, no display credentials or network."""
import base64
import re
import struct
import sys
import tempfile
import time
import zlib
from pathlib import Path

sys.dont_write_bytecode = True
from tui_pty import Terminal

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
READ = b"\x1b]5522;type=read:id="
END = b"\x1b\\"
MIME = b"aW1hZ2UvcG5n"


def chunk(tag, payload):
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload))


def quiet(t):
    # Give the UI a quiet poll after it has displayed the attachment.
    until = time.monotonic() + .09
    while time.monotonic() < until:
        t.pump()


def act(t, keys, expect):
    quiet(t)
    mark = len(t.data)
    t.send(keys)
    t.wait(expect, mark, timeout=3)
    return t.data[mark:]


def files(root):
    valid = root / "my screenshot"
    valid.write_bytes(PNG)
    (root / "link.png").symlink_to(valid)
    (root / "huge").write_bytes(b"x" * (2 * 1024 * 1024 + 1))
    t = Terminal(root)
    try:
        act(t, b"\x16", b"No PNG clipboard")
        act(t, b"/image link.png\r", b"requires a regular single-link file")
        act(t, b"/image ../file.png\r", b"Invalid workspace")
        act(t, b"/image huge\r", b"exceeds capacity")
        act(t, b"/image absent\r", b"PNG file not found")
        malformed = [b"text", PNG[:-1], PNG + b"x", PNG[:44] + bytes([PNG[44] ^ 1]) + PNG[45:],
                     PNG[:33] + chunk(b"acTL", struct.pack(">II", 1, 0)) + PNG[33:],
                     PNG[:33] + chunk(b"IDAT", b"junk") + PNG[-12:]]
        for data in malformed:
            (root / "bad.png").write_bytes(data)
            act(t, b"/image bad.png\r", b"Invalid or animated PNG")
        (root / "bad.png").write_bytes(PNG[:8] + chunk(b"IHDR", struct.pack(">I", 4097) + PNG[20:29]) + PNG[33:])
        act(t, b"/image bad.png\r", b"PNG dimensions exceed")
        assert b"RUNNING" not in t.data
        act(t, b"/image my screenshot\r", b"PNG 1x1")
        quiet(t)
        act(t, b"\r", b"Add a question")
        act(t, b"\x16", b"One PNG per task")
        act(t, b"\x10", b"before input recall")
        quiet(t)
        act(t, b"!touch never\r", b"Esc removes PNG before commands")
        act(t, b"\x15/image my screenshot\r", b"PNG 1x1")
        act(t, b"keep me\x1b", b"PNG removed")
        quiet(t)
        act(t, b"\r", b"COMPLETED")
        assert b"Included one PNG" not in t.data and not (root / "never").exists()
        for index in range(4):
            label = act(t, b"/image my screenshot\r", b"PNG 1x1")
            length = re.search(rb"PNG 1x1 +(\d+) bytes", label)[1]
            quiet(t)
            mark = len(t.data)
            t.send(b"ask " + str(index).encode() + b"\r")
            t.wait(b"COMPLETED", mark)
            assert b"received " + length + b" PNG bytes" in t.data[mark:]
        act(t, b"/image my screenshot\r", b"Four PNGs")
        act(t, b"/new\r", b"New empty session")
        act(t, b"/image my screenshot\r", b"PNG 1x1")
        quiet(t)
        act(t, b"/new\r", b"New empty session")
        act(t, b"/permissions none\r", b"Read/send")
        act(t, b"/image my screenshot\r", b"Read/send not allowed")
        t.send(b"\x04")
        t.finish()
    finally:
        t.close()


def request(t, keys):
    data = act(t, keys, b";" + MIME + END)
    return re.search(re.escape(READ) + rb"([0-9a-f]{16});", data)[1]


def packet(nonce, status, payload=b"", mime=MIME):
    return (b"\x1b]5522;id=" + nonce + b":type=read:status=" + status +
            (b":mime=" + mime + b";" + payload if status == b"DATA" else b"") + END)


def kitty(root):
    t = Terminal(root, term="xterm-kitty")
    try:
        act(t, b"\x1b[200~\x16\r\x1b[201~", b"Paste rejected")
        assert READ not in t.data
        old = request(t, b"/image\r")
        act(t, b"\x1b", b"PNG removed")
        stale = packet(old, b"OK") + packet(old, b"DATA", base64.b64encode(PNG)) + packet(old, b"DONE")
        nonce = request(t, stale + b"describe this\x16")
        assert nonce != old
        act(t, stale + packet(nonce, b"EPERM"), b"permission denied")
        for data, mime in [(b"AA==", b"bad"), (b"AR==", MIME), (b"AA=!", MIME)]:
            nonce = request(t, b"\x16")
            act(t, packet(nonce, b"OK") + packet(nonce, b"DATA", data, mime), b"Invalid")
        nonce = request(t, b"\x16")
        act(t, b"\r", b"Input ignored")
        t.send(packet(nonce, b"OK"))
        # A large ancillary chunk must not survive normalization or reach the UI.
        data = PNG[:33] + chunk(b"tEXt", b"private\x00" + b"hidden" * 1000) + PNG[33:]
        for pos in range(0, len(data), 4096):
            t.send(packet(nonce, b"DATA", base64.b64encode(data[pos:pos + 4096])))
        label = act(t, packet(nonce, b"DONE") + b"\r", b"PNG 1x1")
        quiet(t)
        assert b"Early Enter ignored" in t.data
        assert int(re.search(rb"PNG 1x1 +(\d+) bytes", label)[1]) < len(PNG) + 64
        assert b"RUNNING" not in t.data and b"hidden" not in t.data and b"iVBORw0KGgo" not in t.data
        act(t, b"\r", b"COMPLETED")
        assert b"describe this" in t.data and b"Offline demo received" in t.data
        mark = len(t.data)
        t.send(b"\x10")
        t.wait(b"Recalled input only", mark)
        assert b"PNG 1x1" not in t.data[mark:]
        t.send(b"\x04")
        t.finish()
    finally:
        t.close()


def approval(root):
    t = Terminal(root, ["--allow-write"], term="xterm-kitty")
    try:
        t.send(b"write denied nope\r")
        t.approval()
        act(t, b"\x16", b"PNG needs an idle manual task")
        act(t, b"\r", b"REFUSED")
        assert READ not in t.data and not (root / "denied").exists()
        t.send(b"\x04")
        t.finish()
    finally:
        t.close()


def native(home):
    from tui_login import prompt, returned
    root = home / "pixels"
    root.mkdir()
    t = Terminal(root, home=home, term="xterm-kitty", arguments=["--model", "gpt-6.3-astra"], no_color=True)
    try:
        prompt(t)
        returned(t, b"Signed in to Codex")
        for rgb, answer in ((b"\xff\0\0", b"PIXEL_RED"), (b"\0\xff\0", b"PIXEL_GREEN"), (None, b"NO_IMAGE")):
            act(t, b"/new\r", b"New empty session")
            t.send(b"ASK_PIXEL")
            if rgb:
                nonce = request(t, b"\x16")
                data = (PNG[:8] + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) +
                        chunk(b"IDAT", zlib.compress(b"\0" + rgb)) + PNG[-12:])
                reply = packet(nonce, b"OK") + packet(nonce, b"DATA", base64.b64encode(data)) + packet(nonce, b"DONE")
                label = act(t, reply, b"Resent until /new")
                assert b"codex  PNG 1x1" in label
            act(t, b"\r", answer)
            assert b"iVBORw0KGgo" not in t.data
        t.send(b"\x04")
        t.finish()
    finally:
        t.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        workspace = Path(folder)
        if sys.argv[2:] == ["--provider"]:
            native(workspace)
        else:
            files(workspace)
            kitty(workspace)
            approval(workspace)
