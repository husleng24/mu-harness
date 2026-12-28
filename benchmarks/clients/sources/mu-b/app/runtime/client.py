"""Trusted host controller for one restricted submission. No project code runs here."""
import base64
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import signal
import shutil
import tempfile
import socket
import stat
import subprocess
import sys
import threading
import zlib


BASE = Path(__file__).resolve().parent
FRAME = 2 * 1024 * 1024
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
NAME = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*(/[a-zA-Z0-9_][a-zA-Z0-9_.-]*){0,11}")


class Stopped(Exception):
    pass


def check(condition, reason):
    if not condition:
        raise Stopped(reason)


def encoded(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def emit(data):
    check(len(data) < FRAME, "display capacity")
    sys.stdout.buffer.write(data + b"\n")
    sys.stdout.buffer.flush()


def notify(name, **fields):
    emit(b"!" + name.encode() + b" " + encoded(fields))


def approve(kind, **fields):
    emit(b"?" + kind.encode() + b" " + encoded(fields))
    answer = sys.stdin.buffer.readline(5)
    check(answer in (b"yes\n", b"no\n"), "approval lost")
    return answer == b"yes\n"


def canonical(path):
    check(path.is_absolute() and path == path.resolve(strict=True), "noncanonical root")
    return path


def identity(path):
    s = os.stat(path, follow_symlinks=False)
    check(stat.S_ISDIR(s.st_mode), "not a directory")
    return s.st_dev, s.st_ino


def outside(directory, ancestor):
    origin = identity(ancestor)
    return all(identity(path) != origin for path in (directory, *directory.parents))


def contains(directory, name, *, target=False):
    """Check spelling with bounded memory. A target must exclude every case alias."""
    found = False
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.name == name:
                if not target:
                    return True
                found = True
            elif target:
                check(entry.name.lower() != name.lower(), "ambiguous target path")
    return found


def regular(directory, name, limit):
    with contextlib.ExitStack() as stack:
        parent = os.open(directory, DIRECTORY)
        stack.callback(os.close, parent)
        parts = name.split("/")
        for part in parts[:-1]:
            check(contains(parent, part), "input spelling mismatch")
            parent = os.open(part, DIRECTORY, dir_fd=parent)
            stack.callback(os.close, parent)
        check(contains(parent, parts[-1]), "input spelling mismatch")
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(fd)
            check(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_size <= limit,
                  "file type or size")
            data = stream.read(limit + 1)
            after = os.fstat(fd)
            check(before.st_mode == after.st_mode and before.st_ctime_ns == after.st_ctime_ns and len(data) == before.st_size and before.st_mtime_ns == after.st_mtime_ns,
                  "input changed")
            return (before.st_dev, before.st_ino, before.st_mode, before.st_mtime_ns, before.st_ctime_ns), data


def snapshot(root, spec, target):
    size, seen, identities, contents = 0, set(), [], []
    build = spec["build"]
    check(0 < len(spec["files"]) <= (1024 if build else 64), "manifest count")
    for name, editable in spec["files"]:
        check(NAME.fullmatch(name) and len(name) < 256 and name.lower() not in seen and
              type(editable) is bool, "input path")
        seen.add(name.lower())
        info, data = regular(root, name, 1048576 if build and not editable else 262144)
        size += len(data)
        check(size <= (16777216 if build else 524288), "manifest capacity")
        identities.append(info)
        contents.append(base64.b64encode(data).decode("ascii"))
    for old, new in spec["changes"]:
        check(old is None or (NAME.fullmatch(old) and old.lower() in seen), "missing original path")
        if new is not None:
            check(NAME.fullmatch(new) and len(new) < 256, "invalid target path")
            parent = root
            for part in new.split("/"):
                if not contains(parent, part, target=True):
                    break
                parent /= part
                check(parent != root / new and not parent.is_symlink() and parent.is_dir(), "target conflict")
    if target:
        check(not os.path.lexists(target), "delivery target exists")
    return (identity(root), identity(target.parent) if target else None, identities), contents


def publish(target, expected, patch):
    """Commit one checked byte sequence to an absent leaf. Never overwrite."""
    leaf = ".mu-" + secrets.token_hex(16)
    directory = os.open(target.parent, DIRECTORY)
    made = linked = False
    try:
        s = os.fstat(directory)
        check(expected == (s.st_dev, s.st_ino), "delivery directory changed")
        fd = os.open(leaf, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
        made = True
        with os.fdopen(fd, "wb") as stream:
            stream.write(patch)
            stream.flush()
            os.fsync(fd)
        os.link(leaf, target.name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        linked = True
        os.unlink(leaf, dir_fd=directory)
        made = False
        os.fsync(directory)
        check(regular(target.parent, target.name, 262144)[1] == patch, "readback failed")
    except BaseException:
        notify("publication_uncertain", linked=linked, sha256=hashlib.sha256(patch).hexdigest())
        raise
    finally:
        try:
            if made:
                os.unlink(leaf, dir_fd=directory)
        finally:
            os.close(directory)
    notify("published", durable=True, applied=False, committed=False, sha256=hashlib.sha256(patch).hexdigest())


def receive(stream, limit=FRAME):
    data = stream.readline(limit + 1)
    check(0 < len(data) <= limit and data.endswith(b"\n"), "guest channel closed or frame over limit")
    return data[:-1]


def cleanup(data):
    check(data.startswith(b"CLEAN ") and len(data) < 8192, "cleanup not acknowledged")
    facts = json.loads(data[6:])
    check(isinstance(facts, dict) and type(facts.get("ok")) is bool and
          type(facts.get("exit")) is int and isinstance(facts.get("reason"), str), "invalid cleanup")
    notify("cleanup", **facts)
    return facts


def guest_event(reader, limit=FRAME):
    # The supervisor owns the channel before and after the relay. If the
    # relay never starts or stops early, CLEAN can replace any pending reply.
    data = receive(reader, max(limit, 8192))
    if data.startswith(b"CLEAN "):
        facts = cleanup(data)
        raise Stopped("guest stopped before finish (" + facts["reason"] + ")")
    check(len(data) < limit, "guest frame over limit")
    return data


def send(stream, data):
    stream.write(data + b"\n")
    stream.flush()


def upload(reader, writer, nonce, values):
    body = encoded(values)
    check(len(body) < 24 * 1024 * 1024, "input frame limit")
    send(writer, nonce + b" " + hashlib.sha256(body).hexdigest().encode())
    if sys.platform == "darwin":
        return
    packed = zlib.compress(body, 1)
    offset = 0
    notify("upload", bytes=len(body), compressed=len(packed))
    while True:
        check(guest_event(reader, 64) == b"NEXT " + str(offset).encode(), "input block out of sequence")
        chunk = packed[offset:offset + 3072]
        send(writer, base64.b64encode(chunk))
        if not chunk:
            break
        offset += len(chunk)
        if offset % (128 * 3072) == 0:
            notify("transferred", bytes=offset)


def initrd(stream, image, data):
    """Append a single fixed, non-executable input to a private boot image.

    No project path becomes an archive entry. The operator image remains
    immutable. Linux unpacks this second newc archive after the toolchain.
    """
    check(len(data) < 24 * 1024 * 1024, "input frame limit")
    with image.open("rb") as original:
        shutil.copyfileobj(original, stream)
    for name, mode, body in [(b"authorized.input", 0o100400, data), (b"TRAILER!!!", 0, b"")]:
        fields = (1, mode, 1001, 1001, 1, 0, len(body), 0, 0, 0, 0, len(name) + 1, 0)
        stream.write(b"070701" + b"".join(b"%08x" % x for x in fields) + name + b"\0")
        stream.write(b"\0" * (-stream.tell() % 4))
        stream.write(body)
        stream.write(b"\0" * (-stream.tell() % 4))
    stream.write(b"\0" * (-stream.tell() % 512))
    stream.seek(0)


@contextlib.contextmanager
def backend(values):
    if sys.platform == "linux":
        with socket.socket(socket.AF_UNIX) as channel:
            channel.settimeout(600)
            channel.connect("/run/mu.sock")
            import struct
            _, uid, _ = struct.unpack("3i", channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            check(uid == 0, "invalid supervisor identity")
            with channel.makefile("rb") as reader, channel.makefile("wb") as writer:
                yield reader, writer
    elif sys.platform == "darwin":
        image = BASE / "image"
        for name in ("kernel", "initrd.cpio"):
            check((image / name).is_file(), "missing guest image")
        with tempfile.NamedTemporaryFile(dir=BASE) as stream:
            initrd(stream, image / "initrd.cpio", encoded(values))
            with qemu(image, stream.name) as channel:
                yield channel
    else:
        raise Stopped("unsupported platform")


@contextlib.contextmanager
def qemu(image, archive):
    command = [BASE / "qemu-system-aarch64", "-accel", "hvf", "-machine", "virt,highmem=off",
               "-cpu", "host", "-smp", "4", "-m", "3072", "-nodefaults", "-no-reboot",
               "-display", "none", "-serial", "stdio", "-nic", "none", "-kernel", "kernel",
               "-initrd", archive, "-append", "console=ttyAMA0 rdinit=/init loglevel=0 panic=1"]
    with subprocess.Popen(command, cwd=image, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, start_new_session=True) as guest:
        try:
            yield guest.stdout, guest.stdin
            check(guest.wait(timeout=15) == 0, "guest exit")
        finally:
            if guest.poll() is None:
                guest.kill()
                guest.wait()


def model(body):
    """Run one separately configured host transport, never a workspace executable."""
    with subprocess.Popen([BASE / "model"], cwd=BASE, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, start_new_session=True) as peer:
        try:
            send(peer.stdin, body)
            peer.stdin.close()
            reply = receive(peer.stdout, 1048577)
            check(not peer.stdout.read(1) and peer.wait(timeout=5) == 0, "model transport failed")
            return reply
        finally:
            if peer.poll() is None:
                peer.kill()
                peer.wait()


def execute(reader, writer, task, spec, contents, target, unchanged):
    nonce = secrets.token_hex(16).encode()
    check(guest_event(reader, 64) == b"MU1", "invalid guest")
    send(writer, b"build" if spec["build"] else b"small")
    check(guest_event(reader, 64) == b"READY", "preparation failed")
    upload(reader, writer, nonce, {"spec": spec, "contents": contents, "task": task})
    calls = seq = 0
    answered = verified = offered = False
    patch = None
    while True:
        seq += 1
        prefix = nonce + b" " + str(seq).encode() + b" "
        event = guest_event(reader)
        check(event.startswith(prefix), "stale guest response")
        op, body = event[len(prefix):].split(b" ", 1)
        data = json.loads(body)
        check(isinstance(data, dict), "guest payload")
        if op == b"model":
            check(not answered and calls < task["requests"] and data["model"] == task["model"],
                  "dispatch mismatch")
            calls += 1
            notify("dispatch", request=calls)
            reply = model(body)
        elif op == b"approve":
            check(calls and not answered and task["write"], "unexpected action")
            data["arguments"] = json.loads(data["arguments"])
            reply = b"yes" if approve("action", **data) else b"no"
        elif op == b"answer":
            check(calls and not answered and data["dispatches"] == calls, "answer mismatch")
            answered = True
            notify("answer", **data)
            reply = b"ok"
        elif op == b"verify":
            check(answered and spec["verify"] and not verified, "unexpected verification")
            verified = approve("verification", argv=spec["verify"], expected=spec["expected"],
                               timeout_ms=180000 if spec["build"] else 30000)
            reply = b"yes" if verified else b"no"
        elif op == b"publish":
            check(verified and not offered and target and task["write"], "unexpected publication")
            offered = True
            raw = data["patch"].encode()
            check(0 < len(raw) <= 262144 and data["operations"], "invalid review")
            unchanged()
            if approve("export", target=str(target), verification="passed", **data):
                unchanged()
                patch = raw
            reply = b"yes" if patch else b"no"
        elif op == b"finish":
            notify("result", **data)
            facts = cleanup(receive(reader, 8192))
            check(facts["ok"], "cleanup failed")
            check(data["ok"] is True, data.get("stop") or "worker failure")
            check(facts["exit"] == 0, "worker failure")
            check(answered and data["posts"] == calls, "incomplete submission")
            if patch:
                check(data["outcome"] == "staged" and data["staged"] == hashlib.sha256(patch).hexdigest(),
                      "staged patch mismatch")
            elif spec["verify"]:
                check(verified and data["outcome"] == ("refused" if offered else "unchanged"),
                      "verification incomplete")
            else:
                check(data["outcome"] == "none", "unexpected result")
            return patch
        else:
            raise Stopped("unexpected operation")
        send(writer, prefix + reply)


def disconnected():
    poll = select.poll()
    poll.register(sys.stdin.fileno(), select.POLLHUP | select.POLLERR)
    poll.poll()
    os.kill(os.getpid(), signal.SIGTERM)


def cancel(*_):
    raise Stopped("cancelled or timed out")


def main():
    source, root, profile, model_id, requests, steps, timeout, mode, search, tokens, effort, keep, text = sys.argv[1:]
    root = canonical(Path(root))
    source = canonical(Path(source))
    check(outside(BASE, root) and outside(source.parent, root), "deployment separation")
    task = dict(model=model_id, requests=int(requests), steps=int(steps), timeout=int(timeout),
                write=mode == "rw", search=search == "search", tokens=int(tokens), effort=effort,
                keep=int(keep), text=text)
    manifest = json.loads(regular(source.parent, source.name, 524288)[1])
    check(set(manifest) == {"files", "changes", "verify", "expected", "destination"}, "manifest fields")
    destination = manifest.pop("destination")
    target = Path(destination) if destination else None
    if target:
        check(task["write"] and NAME.fullmatch(target.name) and len(target.name) < 256 and
              outside(canonical(target.parent), root) and outside(target.parent, BASE),
              "delivery separation")
    spec = dict(manifest, build=profile == "build")
    check(isinstance(spec["verify"], list) and isinstance(spec["expected"], str) and
          all(isinstance(s, str) and "\0" not in s for s in spec["verify"]), "verification command")
    check(bool(target) == bool(spec["verify"]), "verification requires a selected delivery target")
    if not task["write"]:
        check(not spec["verify"] and not spec["changes"] and not any(x[1] for x in spec["files"]),
              "read-only selection")
    limits = dict(disk_mib=160 if spec["build"] else 32, inodes=8192 if spec["build"] else 2048,
                  memory_mib=768 if spec["build"] else 256, cpu=4 if spec["build"] else 1,
                  pids=64, lease_seconds=900, network=False, writable=task["write"])
    check(approve("start", runtime="linux", profile=profile, limits=limits, workspace=str(root), task=task,
                  files=spec["files"], changes=spec["changes"], target=destination,
                  verifier=spec["verify"], transport=str(BASE / "model")),
          "start denied")
    versions, contents = snapshot(root, spec, target)

    def unchanged():
        check(snapshot(root, spec, target) == (versions, contents), "source or destination drift")

    with backend({"spec": spec, "contents": contents, "task": task}) as (reader, writer):
        patch = execute(reader, writer, task, spec, contents, target, unchanged)
    unchanged()
    if patch:
        publish(target, versions[1], patch)
    emit(b"=closed")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, cancel)
    signal.signal(signal.SIGALRM, cancel)
    signal.alarm(3600)
    threading.Thread(target=disconnected, daemon=True).start()
    try:
        main()
    except (Exception, KeyboardInterrupt) as exc:
        notify("stopped", reason=str(exc) if isinstance(exc, Stopped) else type(exc).__name__)
        sys.exit(1)
