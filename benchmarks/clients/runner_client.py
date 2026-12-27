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


def run(folder, output, *, project=None, disk=None):
    v.require(platform.system() == "Linux" and platform.machine() == "x86_64" and os.getuid() != 0
              and os.access("/dev/kvm", os.R_OK | os.W_OK) and not output.exists(), "unavailable guest")
    args = [sys.executable, "-IB", HERE / "preflight.py", "--guest", "x86_64-kvm", "--cache", folder / "cache",
            "--inputs", folder / "inputs", "--runtime-inputs", folder / "runtime"]
    if project is not None:
        import joint
        import joint_project
        joint.guest.COMMAND = joint_project.READ
        args.extend(["--project", project])
    result = subprocess.run(args, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "TMPDIR": str(folder)},
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
    try:
        v.require(result.returncode == 0, "client guest exit")
        record = receipt(result.stdout)
        if project is not None:
            count = joint.verify(result.stdout.decode().splitlines(), disk["bytes"] // 512)
            submissions = [s for s in result.stdout.decode().splitlines() if s.startswith("SUBMISSION_CHECK ")]
            v.require(submissions == [f"SUBMISSION_CHECK mu-{tag} {n}" for tag in "ab" for n in (2, 1)],
                      "missing independent Submission result")
            record.update(kind="checked_file_read_control", checks=count, project_uid=1010,
                          submission_checks=submissions,
                          identity=v.parse((project/"project.json").read_bytes()), disk=disk,
                          unmounted=True, isolated_namespaces=["pid", "mnt", "net"])
    except Exception:
        markers = (b"SOURCE mu-a ", b"SOURCE mu-b ", b"FILES ", b"INITRD ", b"HOST_GUEST ", b"Linux ",
                   b"BUILD mu-a ", b"BUILD mu-b ", b"CONTROL ", b"CONTROL_ERROR ", b"GUEST_EXIT=0",
                   b"LEDGER ", b"CMake Error", b"Traceback", b"compilation failed", b"TimeoutExpired",
                   b"ModuleNotFoundError", b"ImportError", b"ValueError", b"Permission denied")
        raw = result.stdout + result.stderr
        counts = {k.decode().strip(): raw.count(k) for k in markers if k in raw}
        if project is not None:
            for mark in (b"JOINT_DISKS=verified", b"WORKSPACE=ext4", b"PROJECT_DISK=readonly", b"PROJECT_OK ",
                         b"PROJECT_FAILED ", b"JOINT_DETACHED=1", b"WORK_JOB_EXIT=0", b"WORKSPACE_UNMOUNTED=1",
                         b"not found", b"PermissionError", b"missing work", b"unexpected work", b"UnboundLocalError",
                         b"ModuleNotFoundError", b"TypeError", b"FileNotFoundError", b"RuntimeError", b"OSError",
                         b"missing client runtime", b"guest input collision", b"missing work component",
                         b"not permitted", b"No such file", b"Error loading", b"Error relocating",
                         b"cannot mount", b"mounting", b"Permission denied", b"not a directory", b"not supported",
                         b"AssertionError", b"TimeoutError", b"ImportError", b"invalid argument", b"busy",
                         b"incomplete", b"duplicate work", b"missing module", b"Read-only file system",
                         b"driver error", b"missing correlated", b"missing or extra tool", b"wrong tool",
                         b"required command tool", b"unexpected fixture reply", b"unexpected model",
                         b"unexpected initial feedback", b"client failed", b"invalid client signal", b"invalid command file",
                         b"unverified Submission observation", b"unverified Submission result",
                         b"unexpected Submission grants", b"invalid Submission exchange", b"SUBMISSION_CHECK ",
                         b"missing independent Submission result",
                         b"unexpected request", b"invalid request length", b"unexpected endpoint",
                         b"invalid console frame", b"unexpected reply", b"DIAGNOSTIC", b"SIMULATION codex-2-",
                         b"PROJECT_VERIFIED", b"PROJECT_READ", b"unconfirmed project read", b"project evidence file",
                         b"missing access", b"BlockingIOError", b"project file changed", b"no client activity", b"unclassified",
                         *(label.encode() for label in joint.guest.DIAGNOSTICS.values())):
                if mark in raw:
                    counts[mark.decode().strip()] = raw.count(mark)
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
