#!/usr/bin/python3 -IB
"""One fixed observation, under independent project credentials, in the offline guest."""
import os
from pathlib import Path
import ctypes
import stat
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import guest

OBSERVATION = Path("/run/project-observation")


def verify(lines, sectors):
    expected = ["JOINT_DISKS=verified", f"DISK=/dev/vda RO=1 SECTORS={sectors}",
                "WORKSPACE=ext4 BLOCK_SIZE=4096 AVAILABLE=5242880", "PROJECT_DISK=readonly"]
    for name, uid in guest.CLIENTS.items():
        for limit in (2, 1):
            expected.extend(["PROJECT_VERIFIED", "PROJECT_READ", f"PROJECT_OK {name} {limit} {uid} 1010"])
    expected += ["JOINT_DETACHED=1", "WORK_JOB_EXIT=0", "WORKSPACE_UNMOUNTED=1"]
    prefixes = ("JOINT_", "DISK=", "WORKSPACE", "PROJECT_", "WORK_JOB_EXIT=")
    guest.check([line for line in lines if line.startswith(prefixes)] == expected, "incomplete project proof")
    return len(guest.CLIENTS)*2


def verify_command():
    # Only the supervisor sees the initial guest UID mapping. A nested read-only
    # namespace need not map the owner of this immutable guest file.
    def opener(path, flags):
        return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)

    expected = guest.COMMAND.encode()
    with open("/joint-command", "rb", opener=opener) as stream:
        info = os.fstat(stream.fileno())
        guest.check(info.st_uid == 0 and stat.S_ISREG(info.st_mode)
                    and stat.S_IMODE(info.st_mode) == 0o444 and stream.read(len(expected)+1) == expected,
                    "invalid command file")


def project_check(uid, token):
    import joint_project
    verify_command()
    return joint_project.proof(joint_project.COMMAND, uid, token)


def confirm_read(watch, raw):
    # IN_ACCESS is the only event requested. Reject unmounts, queue overflow,
    # reads of another watch and missing or additional events.
    guest.check(raw == struct.pack("iIII", watch, 1, 0, 0), "unconfirmed project read")


def control(name, limit, token):
    uid = guest.CLIENTS[name]
    observation = project_check(uid, token)
    print("PROJECT_VERIFIED", flush=True)
    verify_command()
    # The project group is gone before the client starts. Give its dedicated
    # group read access to a fresh result, never a command or network endpoint.
    with open(OBSERVATION, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as private:
        try:
            guest.check(private.write(observation) == 33, "project evidence file")
            private.flush()
            fd = private.fileno()
            os.fchown(fd, 0, uid)
            os.fchmod(fd, 0o440)
            info = os.fstat(fd)
            guest.check(info.st_uid == 0 and info.st_gid == uid and stat.S_ISREG(info.st_mode)
                        and stat.S_IMODE(info.st_mode) == 0o440 and info.st_size == 33, "project evidence file")
            libc = ctypes.CDLL(None)
            events = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
            guest.check(events >= 0, "missing access monitor")
            try:
                watch = libc.inotify_add_watch(events, os.fsencode(OBSERVATION), 1)
                guest.check(watch >= 0, "missing access watch")
                guest.check(guest.run(name, limit), "client failed")
                confirm_read(watch, os.read(events, 4096))
                guest.check(os.path.samestat(OBSERVATION.lstat(), info), "project file changed")
                print("PROJECT_READ", flush=True)
            finally:
                os.close(events)
        finally:
            OBSERVATION.unlink()
    print("PROJECT_OK", name, limit, uid, 1010, flush=True)


def start():
    proof = guest.PRIVATE.parent / "proof"
    proof.write_bytes(Path("/joint-token").read_bytes())
    proof.chmod(0o400)
    os.chown(proof, guest.DRIVER, guest.DRIVER)
    return subprocess.run(["/joint-setup"], cwd="/", stdin=subprocess.DEVNULL).returncode


def main():
    import joint_project
    guest.COMMAND = joint_project.READ
    guest.MU_TARGET = 'attempt'
    if sys.argv[1:] != ["project"]:
        return guest.main(after_build=start, proof_path=guest.PRIVATE.parent / "proof")
    guest.check(os.getuid() == 0 and Path.cwd() == Path("/src")
                and Path("/proc/self/cgroup").read_text() == "0::/suite\n"
                and "rdinit=/init" in Path("/proc/cmdline").read_text().split()
                and sorted(os.listdir("/sys/class/net")) == ["lo"], "joint guest identity")
    token = Path("/joint-token").read_text().strip()
    for name in guest.CLIENTS:
        for limit in (2, 1):
            control(name, limit, token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
