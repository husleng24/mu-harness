"""Run and independently check the synthetic x86_64 probes. Suppress raw guest output."""
import argparse
import os
from pathlib import Path
import platform
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_receipts
from goal.journal import v


def receipt(raw):
    lines = raw.decode().splitlines()
    report = check_receipts.check(lines, "x86_64")
    v.require(report["accelerator"] == "kvm" and report["offline_ledger"]["synthetic"] is True,
              "unexpected guest execution")
    lock = v.parse((HERE / "sources.json").read_bytes())
    sources = [f"SOURCE {key} {row['commit']} {row['count']} {row['digest']}" for key, row in lock.items()]
    v.require([line for line in lines if line.startswith("SOURCE ")] == sources, "different sources")
    initrd, = [line.split()[1] for line in lines if line.startswith("INITRD ")]
    files, = [line for line in lines if line.startswith("FILES ")]
    _, count, installed = files.split()
    v.fingerprint(initrd)
    v.fingerprint(installed)
    v.require(count == "1764", "unexpected package inventory")
    entries = {}
    for name in ("clients/bin/node", "clients/codex/bin/codex", "clients/pi/dist/bundle/cli.js"):
        line, = [s for s in lines if s.startswith("ENTRY " + name + " ")]
        digest = line.split()[2]
        v.fingerprint(digest)
        entries[name] = digest
    return dict(report, kind="offline_client_control", model_requests=0, sources=lock, entries=entries,
                installed_files=int(count), installed_sha256=installed, initrd_sha256=initrd, log_sha256=v.sha(raw))


def run(folder, output):
    v.require(platform.system() == "Linux" and platform.machine() == "x86_64" and os.getuid() != 0
              and os.access("/dev/kvm", os.R_OK | os.W_OK) and not output.exists(), "unavailable guest")
    args = [sys.executable, "-IB", HERE / "preflight.py", "--guest", "x86_64-kvm", "--cache", folder / "cache",
            "--inputs", folder / "inputs", "--runtime-inputs", folder / "runtime"]
    result = subprocess.run(args, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "TMPDIR": str(folder)},
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
    try:
        v.require(result.returncode == 0, "client guest exit")
        record = receipt(result.stdout)
    except Exception:
        markers = (b"SOURCE mu-a ", b"SOURCE mu-b ", b"FILES ", b"INITRD ", b"HOST_GUEST ", b"Linux ",
                   b"BUILD mu-a ", b"BUILD mu-b ", b"CONTROL ", b"CONTROL_ERROR ", b"GUEST_EXIT=0",
                   b"LEDGER ", b"CMake Error", b"Traceback", b"compilation failed", b"TimeoutExpired",
                   b"ModuleNotFoundError", b"ImportError", b"ValueError", b"Permission denied")
        raw = result.stdout + result.stderr
        counts = {k.decode().strip(): raw.count(k) for k in markers if k in raw}
        print("Client control stopped", result.returncode, counts, v.sha(raw), flush=True)
        raise
    with output.open("x") as out:
        out.write(v.canonical(record) + "\n")
    print("Verified", len(record["controls"]), "controls", record["offline_ledger"]["settled"],
          "simulated requests", record["log_sha256"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        run(args.folder.resolve(strict=True), args.output)
    except Exception as exc:
        raise SystemExit("Offline control failed: " + type(exc).__name__) from None
