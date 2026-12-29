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


def edit_facts(tag, facts, allowed):
    for key in ("request_sha256", "reply_sha256"):
        v.require(type(facts[key]) is list and len(facts[key]) == len(set(facts[key])) == 3,
                  "missing or repeated edit exchange")
        for stamp in facts[key]:
            v.fingerprint(stamp)
    expected = dict(requests=3, allowed=1+int(allowed), denied=int(not allowed),
                    write_status="ok" if allowed else "denied", read_status="ok" if allowed else "error",
                    read_code="none" if allowed else "read_open", request_sha256=facts["request_sha256"],
                    reply_sha256=facts["reply_sha256"])
    v.require(v.canonical(expected) == v.canonical(facts), "incorrect edit observations")
    return dict(facts, case=tag, created=int(allowed))


def guest_report(lines, *, study=False):
    selected = list(check_receipts._records(lines))
    kinds = [k for k, _ in selected]
    v.require(kinds == ["HOST_GUEST", "Linux", "BUILD", "BUILD", "memory.peak", "count",
                        "pids.peak", "count", "cpu.stat", "usage_usec", "cgroup.events",
                        "populated", "frozen", "exit", "HOST_ELAPSED_MS"], "missing guest records")
    values = [value for _, value in selected]
    v.require(values[0] == "x86_64 kvm" and values[1].split()[-2:] == ["x86_64", "GNU/Linux"]
              and values[11:14] == ["0", "0", "0"], "guest not clean")
    elapsed = check_receipts._number(values[14])
    # The study includes the 600 s build and one 3 h session. Keep the original control limit.
    v.require(elapsed < (11400000 if study else 300000), "client guest deadline")
    builds = {}
    for key, row in zip(("mu-a", "mu-b"), values[2:4], strict=True):
        name, digest = row.split()
        v.fingerprint(digest)
        v.require(name == key and digest not in builds.values(), "incorrect build")
        builds[key] = digest
    return dict(arch="x86_64", accelerator="kvm", host_elapsed_ms=elapsed, builds=builds,
                memory_peak_bytes=check_receipts._number(values[5]), pids_peak=check_receipts._number(values[7]),
                cpu_usage_usec=check_receipts._number(values[9]), final_populated=0, guest_exit=0,
                synthetic=True)


def edit_report(lines, sectors):
    import edit_job
    summary = guest_report(lines)
    observed = [s for s in lines if s.startswith(("JOINT_", "DISK=", "WORKSPACE", "EDIT_", "WORK_JOB_EXIT="))]
    expected = ["JOINT_DISKS=verified", f"DISK=/dev/vda RO=1 SECTORS={sectors}",
                "WORKSPACE=ext4 BLOCK_SIZE=4096 AVAILABLE=5242880"]
    controls, frozen = [], []
    for name, allow in edit_job.CASES:
        tag = edit_job.label(name, allow)
        prefix = "EDIT_CLOSED "+tag+" "
        line = observed[len(expected)]
        v.require(line.startswith(prefix), "unexpected edit order")
        controls.append(edit_facts(tag, v.parse(line[len(prefix):]), allow))
        expected.append(line)
        frozen.append(f"EDIT_FROZEN {tag} {int(allow)}")
    _, count, stamp = observed[len(expected)].split()
    v.fingerprint(stamp)
    expected += [f"EDIT_BASE {count} {stamp}", *frozen, "EDIT_DETACHED=1", "WORK_JOB_EXIT=0", "WORKSPACE_UNMOUNTED=1"]
    v.require(observed == expected, "missing frozen project or teardown")
    return dict(summary, controls=controls, base_entries=check_receipts._number(count), base_sha256=stamp,
                simulated_requests=sum(item["requests"] for item in controls))


def receipt(raw, *, edit_sectors=None, delivery=False):
    lines = raw.decode().splitlines()
    if delivery:
        report = guest_report(lines)
    elif edit_sectors is not None:
        report = edit_report(lines, edit_sectors)
    else:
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


def run(folder, output, *, project=None, disk=None, edits=False, delivery=None, linked=None):
    v.require(linked is None or delivery is not None, "unexpected delivery link")
    v.require(platform.system() == "Linux" and platform.machine() == "x86_64" and os.getuid() != 0
              and os.access("/dev/kvm", os.R_OK | os.W_OK) and not output.exists(), "unavailable guest")
    args = [sys.executable, "-IB", HERE / "preflight.py", "--guest", "x86_64-kvm", "--cache", folder / "cache",
            "--inputs", folder / "inputs", "--runtime-inputs", folder / "runtime"]
    if project is not None:
        import joint
        import joint_project
        joint.guest.COMMAND = joint_project.READ
        args.extend(["--project", project])
    if delivery is not None:
        v.require(not edits and project is not None and disk == delivery["disk"], "missing delivery project")
        args.append("--linked-delivery" if linked is not None else "--delivery")
    if edits:
        v.require(project is not None and disk is not None, "missing edit project")
        args.append("--edits")
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "TMPDIR": str(folder)}
    if linked is not None:
        result = linked.process(args, env)
    else:
        result = subprocess.run(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=600)
    try:
        v.require(result.returncode == 0, "client guest exit")
        if delivery is not None:
            import runner_delivery
            record = receipt(result.stdout, delivery=True)
            record.update(runner_delivery.review(result.stdout.decode().splitlines(), project, delivery))
        elif edits:
            record = receipt(result.stdout, edit_sectors=disk["bytes"] // 512)
            record.update(kind="native_edit_control", unmounted=True, disk=disk,
                          identity=v.parse((project/"project.json").read_bytes()))
        else:
            record = receipt(result.stdout)
        if project is not None and not edits and delivery is None:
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
                         b"EDIT_CLOSED", b"EDIT_FROZEN", b"EDIT_BASE", b"EDIT_DETACHED",
                         b"edit fixture failed", b"edit client failed", b"unexpected edit", b"unexpected note",
                         b"incorrect edit", b"unapproved tree change", b"unfrozen edit", b"special file",
                         b"cannot remount", b"Traceback", b"FileExistsError", b"invalid edit",
                         b"project helper failed", b"project readback", b"delivery grant", b"invalid native shell exchange",
                         b"delivery mount", b"delivery command", b"invalid project tree", b"unexpected project commit",
                         b"workspace namespace failed", b"open_tree", b"mount_setattr", b"move_mount", b"workspace owner",
                         b"unexpected workspace mount", b"workspace nested mapping", b"delivery mapped file",
                         b"DELIVERY_VIEW", b"DELIVERY_APPROVED", b"DELIVERY_CLOSED", b"DELIVERY_FROZEN", b"DELIVERY_COLLECTED",
                         b"DELIVERY_DETACHED", b"delivery guest", b"delivery permission", b"delivery peer",
                         b"delivery mount", b"delivery command", b"delivery drift", b"delivery note",
                         b"delivery file", b"delivery drain", b"delivery observations", b"delivery exit",
                         b"delivery client", b"delivery collector", b"delivery receipt", b"delivery bundle",
                         b"project process failed", b"project mount", b"project group", b"project credentials",
                         b"invalid project", b"unexpected project", b"commit mount", b"commit output",
                         b"delivery fixture failed", b"unavailable", b"delivery arguments",
                         *(f"DELIVERY_FAIL_{index}".encode() for index in range(9)),
                         *(f"EDIT_FAIL_{index}".encode() for index in range(7)),
                         *(label.encode() for label in joint.guest.DIAGNOSTICS.values())):
                if mark in raw:
                    counts[mark.decode().strip()] = raw.count(mark)
        print("Client control stopped", result.returncode, counts, v.sha(raw), flush=True)
        raise
    with output.open("x") as out:
        out.write(v.canonical(record) + "\n")
    requests = record["simulated_requests"] if edits or delivery is not None else record["offline_ledger"]["settled"]
    print("Verified", len(record["controls"]), "controls", requests,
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
