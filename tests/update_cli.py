#!/usr/bin/env python3
"""Two real CLI builds, an isolated installation and a file-backed GET transport."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
from tui_pty import Terminal
from tui_layout import frame

LINUX = "linux-x86_64-gnu-full-v1"
MAC = "macos-universal2-full-v1"
TARGET, OTHER = (MAC, LINUX) if sys.platform == "darwin" else (LINUX, MAC)
AUTO = "payload.json 5000"
MANUAL = "payload.json 15000"
DOWNLOAD = f"0.2.0-mu-{TARGET} 120000"


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(65536), b""):
            h.update(block)
    return h.hexdigest()


class Installation:
    def __init__(self, root, a, b):
        self.home = root / "home"
        self.workspace = root / "project"
        self.feed = self.home / "feed"
        self.cache = self.home / ".cache/mu/update-v1.json"
        self.mu = self.home / ".local/share/mu/bin/mu"
        self.requests = self.feed / "requests"
        self.binary = self.feed / f"0.2.0-mu-{TARGET}"
        self.workspace.mkdir()
        self.home.mkdir(mode=0o700)
        self.feed.mkdir()
        for directory in (".local", ".local/share", ".local/share/mu", ".local/share/mu/bin"):
            (self.home / directory).mkdir(mode=0o700)
        shutil.copyfile(a, self.mu)
        self.mu.chmod(0o700)
        shutil.copyfile(b, self.binary)
        self.original = self.mu.stat()
        self.old_digest, self.new_digest = digest(a), digest(b)
        self.publish()
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
        for key in ("ASAN_OPTIONS", "UBSAN_OPTIONS"):
            if key in os.environ:
                self.env[key] = os.environ[key]

    def publish(self, version="0.2.0", missing=False):
        assets = [{"name": "mu-" + OTHER, "size": 1, "sha256": "f" * 64}]
        if not missing:
            assets.append({"name": "mu-" + TARGET, "size": self.binary.stat().st_size,
                           "sha256": digest(self.binary)})
        payload = {"schema": 1, "project": "husleng24/mu-harness", "tag": "v" + version,
                   "channel": "stable", "assets": assets}
        (self.feed / "payload.json").write_text(json.dumps(payload), encoding="utf-8")

    def command(self, *args, status=0, disabled=False, binary=None):
        env = self.env.copy()
        if disabled:
            env["MU_NO_UPDATE_CHECK"] = "1"
        result = subprocess.run([binary or self.mu, *args], cwd=self.workspace, env=env, input=b"y\n",
                                capture_output=True, timeout=10)
        assert result.returncode == status, (args, result)
        assert b"check failed:" not in result.stderr, result
        return result

    def terminal(self, *args, disabled=False, binary=None, xdg=None):
        # Terminal builds its own clean environment. Use env to change only
        # the selected CLI invocation without altering the test process.
        command = [str(binary or self.mu), *args]
        if disabled:
            command = ["/usr/bin/env", "MU_NO_UPDATE_CHECK=1", *command]
        if xdg:
            command = ["/usr/bin/env", f"XDG_CACHE_HOME={xdg}", *command]
        return closing(Terminal(self.workspace, binary=command[0], arguments=command[1:],
                                home=self.home, ready=not args or args[0] != "update",
                                dimensions=(40, 132)))

    def expect(self, *requests):
        actual = self.requests.read_text().splitlines() if self.requests.exists() else []
        assert actual == list(requests), (actual, requests)
        if actual:
            self.requests.write_text("")

    def await_request(self, term):
        deadline = time.monotonic() + 5
        while not self.requests.exists() or not self.requests.stat().st_size:
            term.pump()
            assert time.monotonic() < deadline and term.status is None, term.data[-1000:]

    def amend_cache(self, **fields):
        value = json.loads(self.cache.read_text())
        value.update(fields)
        self.cache.write_text(json.dumps(value))

    def await_cache(self, term, version):
        deadline = time.monotonic() + 5
        while not self.cache.exists() or json.loads(self.cache.read_text())["version"] != version:
            term.pump()
            assert time.monotonic() < deadline and term.status is None, term.data[-1000:]

    def unchanged(self):
        assert os.path.samestat(self.original, self.mu.stat())
        assert digest(self.mu) == self.old_digest
        assert list(self.mu.parent.iterdir()) == [self.mu]

    def answer(self, reply, status):
        with self.terminal("update") as term:
            term.wait(b"[y/N] ")
            assert b"0.1.0" in term.data and b"0.2.0" in term.data and bytes(self.mu) in term.data
            self.expect(MANUAL)
            term.send(reply + b"\r")
            term.finish(status, initialized=False)
            assert b"check failed:" not in term.data and b"Installed mu" not in term.data
            if status == 1:
                assert b"SHA-256" in term.data, term.data
        self.unchanged()


def startup(install):
    version = install.command("--version")
    assert version.stdout == f"mu 0.1.0 (official, {TARGET})\n".encode() and not version.stderr
    install.command("--help")
    install.command("update", "--unknown", status=2)
    quiet_start(install, "--demo")
    quiet_start(install, disabled=True)
    assert not install.cache.exists()
    install.expect()

    # Delay the first response until an edit has already reached the screen.
    hold = install.feed / "hold"
    hold.touch()
    with install.terminal() as term:
        term.send(b"draft while checking")
        frame(term, 40, 132, lambda text: "draft while checking" in text)
        assert b"Update available" not in term.data
        install.await_request(term)
        hold.unlink()
        install.await_cache(term, "0.2.0")
        term.send(b" stays")
        frame(term, 40, 132, lambda text: "draft while checking stays" in text and "Update available" not in text)
        term.send(b"\x15")
        frame(term, 40, 132, lambda text: "Update available" in text and "mu update" in text and "0.2.0" in text)
        term.send(b"/quit\r")
        term.finish()
    install.expect(AUTO)
    assert install.cache.stat().st_mode & 0o777 == 0o600
    assert not (install.home / ".mu").exists()
    with install.terminal("tui") as term:
        frame(term, 40, 132, lambda text: "Update available" in text and "mu update" in text)
        term.send(b"/status\r")
        frame(term, 40, 132, lambda text: "Session settings" in text and "Update" in text and "0.2.0" in text)
        term.send(b"/quit\r")
        term.finish()
    install.expect()
    install.unchanged()


def quiet_start(install, *args, **options):
    with install.terminal(*args, **options) as term:
        term.send(b"/status\r")
        term.wait(b"Session settings")
        term.send(b"/quit\r")
        term.finish()
        assert b"Update available" not in term.data


def successful_start(install, *requests):
    with install.terminal() as term:
        frame(term, 40, 132, lambda text: "Update available" in text and "mu update" in text)
        term.send(b"/new\r")
        term.wait(b"New empty session")
        term.send(b"/quit\r")
        term.finish()
    install.expect(*requests)
    cached = json.loads(install.cache.read_text())
    assert cached["target"] == TARGET and cached["version"] == "0.2.0" and cached["matched"] is True


def cache_and_concurrency(install):
    previous = install.cache.read_bytes()
    quiet_start(install, disabled=True)
    install.expect()
    xdg = install.home / "cache with spaces"
    with install.terminal(xdg=xdg) as term:
        term.wait(b"Update available")
        term.send(b"/quit\r")
        term.finish()
    install.expect(AUTO)
    assert (xdg / "mu/update-v1.json").stat().st_mode & 0o777 == 0o600
    assert install.cache.read_bytes() == previous
    install.cache.unlink()
    hold = install.feed / "hold"
    hold.touch()
    with install.terminal() as first:
        install.await_request(first)
        quiet_start(install)
        install.expect(AUTO)
        # Cancel an unfinished request. The next process must acquire the lock.
        first.send(b"/quit\r")
        first.finish()
    hold.unlink()
    successful_start(install, AUTO)

    now = int(time.time())
    install.amend_cache(time=now - 23 * 3600)
    successful_start(install)
    install.amend_cache(time=now - 25 * 3600)
    successful_start(install, AUTO)
    install.amend_cache(time=now + 3600)
    successful_start(install, AUTO)
    install.amend_cache(target=OTHER)
    successful_start(install, AUTO)
    install.amend_cache(matched=False)
    quiet_start(install)
    install.expect()

    for marker, interval in (("limited", 7200), ("bad-signature", 3600)):
        install.amend_cache(time=now - 25 * 3600)
        failure = install.feed / marker
        failure.touch()
        with install.terminal() as term:
            install.await_cache(term, "")
            term.send(b"/status\r")
            frame(term, 40, 132, lambda text: "Update" in text and
                  ("failed" in text.lower() or "rate limited" in text.lower()))
            term.send(b"/quit\r")
            term.finish()
            assert b"Update available" not in term.data
        failure.unlink()
        install.expect(AUTO)
        cached = json.loads(install.cache.read_text())
        assert cached["version"] == "" and max(cached["retry"], 3600) == interval
        install.amend_cache(time=now - interval + 300)
        quiet_start(install)
        install.expect()
        install.amend_cache(time=now - interval - 300)
        successful_start(install, AUTO)

    install.cache.chmod(0o644)
    snapshot = install.cache.read_bytes()
    quiet_start(install)
    install.expect()
    assert install.cache.read_bytes() == snapshot and install.cache.stat().st_mode & 0o777 == 0o644
    install.cache.chmod(0o600)
    install.cache.write_bytes(b'{"invalid":')
    quiet_start(install)
    install.expect()
    assert b"available" in install.command("update", "--check").stdout
    install.expect(MANUAL)
    assert install.cache.read_bytes() == b'{"invalid":'
    install.cache.unlink()
    moved = install.workspace / "relocated"
    shutil.copyfile(install.mu, moved)
    moved.chmod(0o700)
    quiet_start(install, binary=moved)
    install.expect()
    result = install.command("update", "--check", binary=moved)
    assert b"available" in result.stdout and b"(managed)" not in result.stdout
    assert bytes(install.mu) in result.stderr and b"managed" in result.stderr
    install.expect(MANUAL)
    install.command("update", binary=moved, status=1)
    install.expect()
    assert digest(moved) == install.old_digest and not install.cache.exists()
    install.unchanged()
    successful_start(install, AUTO)


def refusal_and_failures(install):
    # Explicit checks bypass the fresh cache and work with automatic checks disabled.
    result = install.command("update", "--check", disabled=True)
    assert result.stdout == b"mu 0.1.0 -> 0.2.0 available (managed)\n", result
    install.expect(MANUAL)
    install.publish(missing=True)
    assert b"incompatible" in install.command("update", "--check").stdout
    install.expect(MANUAL)
    install.publish(version="0.0.9")
    assert b"ahead" in install.command("update", "--check").stdout
    install.command("update")
    install.expect(MANUAL, MANUAL)
    install.unchanged()
    install.publish()
    bad = install.feed / "bad-signature"
    bad.touch()
    assert b"signature" in install.command("update", "--check", status=1).stderr.lower()
    with install.terminal("update") as term:
        term.finish(1, initialized=False)
        assert b"signature" in term.data.lower() and b"[y/N]" not in term.data
    install.expect(MANUAL, MANUAL)
    bad.unlink()
    install.command("update", status=1)
    install.expect(MANUAL)
    for refusal in (b"n", b"", b"yes", b"y\x00"):
        install.answer(refusal, 130)
        install.expect()
    with install.terminal("update") as term:
        term.wait(b"[y/N] ")
        term.send(b"\x03")
        term.finish(130, initialized=False)
    install.expect(MANUAL)
    install.unchanged()

    # The signed length stays valid. Only the digest can detect this change.
    with install.binary.open("r+b") as stream:
        original = stream.read(1)
        stream.seek(0)
        stream.write(bytes([original[0] ^ 1]))
    install.answer(b"y", 1)
    install.expect(DOWNLOAD)
    with install.binary.open("r+b") as stream:
        stream.write(original)
    assert digest(install.binary) == install.new_digest


def replace_and_restart(install):
    with install.terminal() as running:
        running.send(b"old session draft")
        frame(running, 40, 132, lambda text: "old session draft" in text)
        with install.terminal("update") as term:
            term.wait(b"[y/N] ")
            install.expect(MANUAL)
            # A second invocation cannot replace a target under confirmation.
            install.command("update", status=1)
            install.expect()
            install.unchanged()
            install.publish(version="0.3.0")
            term.send(b"y\r")
            term.finish(initialized=False)
            assert b"Installed mu 0.2.0 at " in term.data and bytes(install.mu) in term.data
            install.expect(DOWNLOAD)
        assert not os.path.samestat(install.original, install.mu.stat())
        assert digest(install.mu) == install.new_digest
        assert list(install.mu.parent.iterdir()) == [install.mu]
        running.send(b" continues")
        frame(running, 40, 132, lambda text: "old session draft continues" in text)
        running.send(b"\x15/quit\r")
        running.finish()

    install.publish()
    installed = install.mu.stat()
    assert install.command("--version").stdout == f"mu 0.2.0 (official, {TARGET})\n".encode()
    assert b"mu 0.2.0 current" in install.command("update").stdout
    install.expect(MANUAL)
    assert os.path.samestat(installed, install.mu.stat()) and digest(install.mu) == install.new_digest
    quiet_start(install)
    install.expect()


def main():
    a, b = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    with tempfile.TemporaryDirectory(prefix="mu-update-cli-", dir="/tmp") as root:
        root = Path(root).resolve()
        if os.geteuid() == 0:
            # A container may run CTest as root. Drop privileges permanently
            # before exercising the managed-user path, including its checks.
            a = shutil.copyfile(a, root / "a")
            b = shutil.copyfile(b, root / "b")
            for entry in (a, b, root):
                os.chown(entry, 65534, 65534)
            os.setgroups([])
            os.setgid(65534)
            os.setuid(65534)
        install = Installation(root, a, b)
        startup(install)
        cache_and_concurrency(install)
        saved = {install.workspace / "AGENTS.md": b"fixture rules\n",
                 install.home / ".mu/settings.json": b'{"version":1,"provider":"codex","model":"offline"}',
                 install.home / ".mu/codex.json": b"fixture only",
                 install.home / ".mu/store.db": b"untouched"}
        for path, content in saved.items():
            path.parent.mkdir(exist_ok=True, mode=0o700)
            path.write_bytes(content)
            path.chmod(0o600)
        refusal_and_failures(install)
        replace_and_restart(install)
        for path, content in saved.items():
            assert path.read_bytes() == content, path
    print("update_cli: interactive discovery, cache, verified A to B replacement and restart passed")


if __name__ == "__main__":
    main()
