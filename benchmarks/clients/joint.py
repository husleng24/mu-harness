#!/usr/bin/python3 -IB
"""One fixed observation, under independent project credentials, in the offline guest."""
import os
from pathlib import Path
import signal
import socket
import stat
import struct
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import guest

SOCKET = Path("/run/proof.sock")


def verify(lines, sectors):
    expected = ["JOINT_DISKS=verified", f"DISK=/dev/vda RO=1 SECTORS={sectors}",
                "WORKSPACE=ext4 BLOCK_SIZE=4096 AVAILABLE=5242880", "PROJECT_DISK=readonly"]
    for name, uid in guest.CLIENTS.items():
        for limit in (2, 1):
            expected.extend(["PROJECT_SIGNAL", "PROJECT_RELEASE", f"PROJECT_OK {name} {limit} {uid} 1010"])
    expected += ["JOINT_DETACHED=1", "WORK_JOB_EXIT=0", "WORKSPACE_UNMOUNTED=1"]
    prefixes = ("JOINT_", "DISK=", "WORKSPACE", "PROJECT_", "WORK_JOB_EXIT=")
    guest.check([line for line in lines if line.startswith(prefixes)] == expected, "incomplete project proof")
    return len(guest.CLIENTS)*2


def peer(connection):
    return struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))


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
    joint_project.proof(joint_project.COMMAND, uid, token)


def respond(connection, uid, token):
    """The socket selects no command, arguments, working directory or privileges."""
    connection.settimeout(2)
    guest.check(peer(connection)[1:] == (uid, uid) and connection.recv(2) == b"P"
                and connection.recv(1) == b"", "invalid client signal")
    print("PROJECT_SIGNAL", flush=True)
    project_check(uid, token)
    connection.sendall(token.encode() + b"\n")
    print("PROJECT_RELEASE", flush=True)


def control(name, limit, token):
    verify_command()
    uid = guest.CLIENTS[name]
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(SOCKET))
        try:
            os.chown(SOCKET, 0, uid)
            SOCKET.chmod(0o660)
            server.listen(1)
            server.settimeout(48)
            child = os.fork()
            if child == 0:
                try:
                    connection, _ = server.accept()
                    with connection:
                        respond(connection, uid, token)
                except BaseException as exc:
                    print("PROJECT_FAILED", name, limit, type(exc).__name__, flush=True)
                    os._exit(1)
                os._exit(0)
            try:
                ok = guest.run(name, limit)
                guest.check(ok, "client failed")
                _, status = os.waitpid(child, 0)
                child = None
                guest.check(status == 0, "incomplete project cleanup")
            finally:
                if child is not None:
                    # Wake a blocked accept, but let any in-flight proof drain
                    # its project group before the VM is discarded.
                    server.shutdown(socket.SHUT_RDWR)
                    deadline = time.monotonic() + 9
                    while os.waitpid(child, os.WNOHANG)[0] == 0:
                        if time.monotonic() >= deadline:
                            os.kill(child, signal.SIGKILL)
                            os.waitpid(child, 0)
                            break
                        time.sleep(0.02)
            print("PROJECT_OK", name, limit, uid, 1010, flush=True)
        finally:
            SOCKET.unlink()


def start():
    proof = guest.PRIVATE.parent / "proof"
    proof.write_bytes(Path("/joint-token").read_bytes())
    proof.chmod(0o400)
    os.chown(proof, guest.DRIVER, guest.DRIVER)
    return subprocess.run(["/joint-setup"], cwd="/", stdin=subprocess.DEVNULL).returncode


def main():
    import joint_project
    guest.COMMAND = joint_project.COMMAND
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
