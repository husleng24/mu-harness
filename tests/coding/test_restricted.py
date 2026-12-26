"""Nonprivileged entry checks. No model or guest."""
from pathlib import Path
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp).resolve()
    work = root / "work"
    work.mkdir()
    base = ["--runtime", "restricted", "--deployment", root,
            "--manifest", root / "inputs.json", "--provider", "stdio",
            "--model", "offline", "--workspace", work,
            "--allow-read", "--requests", "1"]

    def start(extra=(), command="run"):
        return subprocess.run([sys.argv[1], command, *base, *extra, "--", "inspect"],
                              input="", capture_output=True, timeout=10,
                              text=True, env={"PATH": "/usr/bin:/bin"})

    result = start()
    assert result.returncode == 1 and "deployment unavailable" in result.stderr, result
    assert not list(work.iterdir())
    for extra in [["--allow-exec"], ["--allow-write"], ["--agents"], ["--plan"],
                  ["--runtime", "local"], ["--allow-write", "--allow-exec"],
                  ["--allow-write", "--allow-exec", "--command-timeout-ms", "30001"]]:
        result = start(extra)
        assert result.returncode == 2 and "restricted selection" in result.stderr, result
    assert start(command="tui").returncode == 1
    (root / "client.py").write_text(
        "import sys\nprint('?approve',flush=True)\n"
        "raise SystemExit(0 if sys.stdin.readline()=='yes\\n' else 1)\n")
    assert start().returncode == 1
    (root / "client.py").write_text("print('!\\x1b[2J')\n")
    result = start()
    assert result.returncode == 1 and "\x1b" not in result.stderr
