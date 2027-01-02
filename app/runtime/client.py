"""Trusted host controller for one restricted submission. No project code runs here."""
import base64
from collections import namedtuple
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
import time
import zlib


BASE = Path(__file__).resolve().parent
FRAME = 2 * 1024 * 1024
SUPPORTS_PREVIOUS = True  # Strip retained bytes before displaying the worker result.
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
NAME = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*(/[a-zA-Z0-9_][a-zA-Z0-9_.-]*){0,11}")


class Stopped(Exception):
    pass


def check(condition, reason):
    if not condition:
        raise Stopped(reason)


def encoded(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def guest_fields(pairs):
    fields = dict(pairs)
    check(len(fields) == len(pairs), "duplicate guest field")
    return fields


def emit(data):
    check(len(data) < FRAME, "display capacity")
    sys.stdout.buffer.write(data + b"\n")
    sys.stdout.buffer.flush()


def notify(name, /, **fields):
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


FileVersion = namedtuple("FileVersion", "device inode mode mtime_ns ctime_ns")


def regular(directory, name, limit, *, missing_ok=False):
    """Read a stable file. Only a missing component can mean a Git deletion."""
    with contextlib.ExitStack() as stack:
        parent = os.open(directory, DIRECTORY)
        stack.callback(os.close, parent)
        parts = name.split("/")
        for i, part in enumerate(parts):
            try:
                leaf = os.stat(part, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError as exc:
                if missing_ok:
                    return None
                raise Stopped("input spelling mismatch") from exc
            check(contains(parent, part), "input spelling mismatch")
            if i < len(parts) - 1:
                parent = os.open(part, DIRECTORY, dir_fd=parent)
                stack.callback(os.close, parent)
        if not stat.S_ISREG(leaf.st_mode) or leaf.st_nlink != 1:
            raise OSError("Expected a single-link regular file " + name)
        fd = os.open(part, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(fd)
            check(os.path.samestat(leaf, before) and stat.S_ISREG(before.st_mode) and
                  before.st_nlink == 1 and before.st_size <= limit,
                  "file type or size")
            data = stream.read(limit + 1)
            after = os.fstat(fd)
            check(before.st_mode == after.st_mode and before.st_ctime_ns == after.st_ctime_ns and len(data) == before.st_size and before.st_mtime_ns == after.st_mtime_ns,
                  "input changed")
            return FileVersion(before.st_dev, before.st_ino, before.st_mode,
                               before.st_mtime_ns, before.st_ctime_ns), data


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
    return versions(root, target, identities), contents


def versions(root, target, identities):
    if target:
        check(not os.path.lexists(target), "delivery target exists")
    return identity(root), identity(target.parent) if target else None, identities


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


def receive(stream, limit=FRAME, source="peer"):
    data = stream.readline(limit + 1)
    check(data, source + " channel closed")
    check(len(data) <= limit, source + " frame over limit")
    check(data.endswith(b"\n"), source + " frame incomplete")
    return data[:-1]


def cleanup(data):
    check(data.startswith(b"CLEAN ") and len(data) < 8192, "cleanup not acknowledged")
    try:
        facts = json.loads(data[6:], object_pairs_hook=guest_fields)
    except (ValueError, RecursionError):
        raise Stopped("invalid cleanup") from None
    check(isinstance(facts, dict) and type(facts.get("ok")) is bool and
          type(facts.get("exit")) is int and isinstance(facts.get("reason"), str), "invalid cleanup")
    # Older supervisors reported only the verdict. Once a breakdown is
    # supplied it must account for the verdict independently of worker exit.
    flags = ("empty", "removed", "unmounted")
    if "errors" in facts or any(key in facts for key in flags):
        errors = facts.get("errors")
        check(all(type(facts.get(key)) is bool for key in flags) and
              isinstance(errors, list) and all(isinstance(error, str) for error in errors),
              "invalid cleanup details")
        check(facts["ok"] == (all(facts[key] for key in flags) and not errors),
              "contradictory cleanup")
    notify("cleanup", **facts)
    return facts


def guest_event(reader, limit=FRAME):
    # The supervisor owns the channel before and after the relay. If the
    # relay never starts or stops early, CLEAN can replace any pending reply.
    data = receive(reader, max(limit, 8192), "guest")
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
    # A compressed toolchain can end at any byte; newc headers are aligned.
    stream.write(b"\0" * (-stream.tell() % 4))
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
    if (image / "architecture").is_file():
        check((image / "architecture").read_bytes() == b"x86_64\n", "unknown guest architecture")
        command = [BASE / "qemu-system-x86_64", "-machine", "pc", "-accel", "tcg,thread=multi",
                   "-cpu", "max", "-smp", "4", "-m", "4096", "-no-user-config", "-nodefaults",
                   "-no-reboot", "-display", "none", "-serial", "stdio", "-monitor", "none",
                   "-nic", "none", "-kernel", "kernel", "-initrd", archive, "-append",
                   "console=ttyS0 rdinit=/init loglevel=0 panic=1"]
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
            reply = receive(peer.stdout, 1048577, "model")
            check(not peer.stdout.read(1) and peer.wait(timeout=5) == 0, "model transport failed")
            return reply
        finally:
            if peer.poll() is None:
                peer.kill()
                peer.wait()


class TransferFailed(Stopped):
    """The CLI completed the exchange without a usable provider response."""


def flash(body, deadline_ms):
    """Forward native Chat JSON to the original CLI's fixed DeepSeek transport."""
    check(len(body) <= 8 << 20 and b"\n" not in body, "native request capacity")
    send(sys.stdout.buffer, b"@" + str(deadline_ms).encode() + b" " + body)
    size = receive(sys.stdin.buffer, 16, "model")
    if size == b"expired":
        return None
    if size == b"0":
        raise TransferFailed("model transport failed")
    check(size.isdigit() and 0 < int(size) <= 1048576, "invalid provider response length")
    raw = sys.stdin.buffer.read(int(size))
    check(len(raw) == int(size), "provider response incomplete")
    # Preserve duplicate fields for validation by the protocol adapter.
    try:
        response = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise TransferFailed("invalid provider response") from None
    reply = raw.replace(b"\r", b" ").replace(b"\n", b" ")
    if isinstance(response, dict) and isinstance(response.get("usage"), dict):
        usage = response["usage"]
        notify("usage", **{k: v for k, v in usage.items() if type(v) is int and k in (
            "prompt_tokens", "completion_tokens", "prompt_cache_hit_tokens", "prompt_cache_miss_tokens")})
    return reply


def dispatch(body, budget, offline, *, max_tokens=None):
    """The guest has charged a decision. Only the controller can spend on a transfer."""
    # C and Python share CLOCK_MONOTONIC on this machine. Python's
    # time.monotonic() may have a different epoch on macOS.
    start_ms = time.clock_gettime_ns(time.CLOCK_MONOTONIC) // 1000000
    left = budget.work_ms()
    if not left:
        return b"!transport", "time_budget"
    cost = budget.cost
    if cost:
        cost.reserve(max_tokens)
    try:
        try:
            reply = model(body) if offline else flash(body, start_ms + left)
        except TransferFailed:
            return b"!transport", "transport_failure"
        if reply is None:
            if cost:
                cost.unsent()
            return b"!transport", "time_budget"
        if cost:
            try:
                cost.settle(reply)
            except (ValueError, RecursionError):
                return b"!transport", "usage_unresolved"
        return reply, None
    finally:
        if cost:
            notify("cost", **cost.report())


def execute(reader, writer, task, spec, contents, target, unchanged, *, native=None, offline=False, budget=None):
    check((native is None) == (budget is None), "missing isolated time budget")
    nonce = secrets.token_hex(16).encode()
    check(guest_event(reader, 64) == b"MU1", "invalid guest")
    send(writer, b"build" if spec["build"] else b"small")
    check(guest_event(reader, 64) == b"READY", "preparation failed")
    upload(reader, writer, nonce, {"spec": spec, "contents": contents, "task": task})
    calls = seq = 0
    answered = verified = offered = False
    patch = offer = checked = interrupted = None
    run, prior_calls = 1, 0
    window = transfer_stop = None
    action_cutoff = False
    while True:
        seq += 1
        prefix = nonce + b" " + str(seq).encode() + b" "
        event = guest_event(reader, (8 << 20) + 256 if native else FRAME)
        check(event.startswith(prefix), "stale guest response")
        op, body = event[len(prefix):].split(b" ", 1)
        data = json.loads(body, object_pairs_hook=guest_fields)
        check(isinstance(data, dict), "guest payload")
        if transfer_stop and not answered:
            check(op in (b"model_failure", b"finish"), "work after failed transfer")
        if native and op in (b"window", b"observed"):
            check(not answered, "late work request")
            if op == b"observed":
                check(calls, "unexpected observation")
                if action_cutoff:
                    check(data["ok"] is False, "unexpected action after cutoff")
                    data["stop"] = "time_budget"
                check("run" not in data, "unexpected guest run identity")
                data["run"] = run
                notify("observation", **native.record(data))
            else:
                check(not data and not native.pending, "unexpected work request")
            # A batch can have more actions. The permission is consumed
            # only if Host actually reaches another model boundary.
            window = "time_budget" if action_cutoff else budget.denial() or "ok"
            reply = (b"ok " + encoded(budget.snapshot(task["requests"], calls))
                     if window == "ok" else window.encode())
        elif op == b"model":
            check(not answered and (not native or (window == "ok" and not native.pending)) and
                  calls < task["requests"] and data["model"] == task["model"],
                  "dispatch mismatch")
            window = None
            calls += 1
            if native:
                tokens = data.get("max_tokens")
                check(data.get("reasoning_effort") == task["effort"] and
                      type(tokens) is int and 0 < tokens <= task["tokens"] and
                      (budget.cost is not None or tokens == task["tokens"]),
                      "native selection mismatch")
                notify("dispatch", request=calls, max_tokens=tokens)
                reply, transfer_stop = dispatch(body, budget, offline, max_tokens=tokens)
            else:
                notify("dispatch", request=calls)
                reply = model(body)
        elif native and op == b"begin":
            check(calls > prior_calls and not answered and not action_cutoff, "unexpected action")
            native.begin(data)
            duration = budget.action(data["name"], task["timeout"])
            action_cutoff = not duration
            reply = b"time_budget" if action_cutoff else b"yes"
            if duration and data["name"] == "bash":
                reply += b" " + str(duration).encode()
        elif native and op == b"checked":
            check(answered and checked is None and not native.pending and data["version"] is not None and
                  (native.state is None or native.state == (data["revision"], data["version"])) and
                  data["verification"] in (("passed", "failed") if spec["verify"] else ("not_run",)),
                  "unexpected candidate check")
            checked = data
            if interrupted:
                checked["stop"] = interrupted
            notify("check", **checked)
            reply = b"ok"
        elif native and op == b"publish":
            check(checked and not offer and data["verified"] is (checked["verification"] == "passed")
                  and 0 < len(data["patch"].encode()) <= 262144 and data["operations"], "invalid candidate")
            # This creates a disposable copy in the guest. The user decides
            # on actual export only after cleanup and local reconstruction.
            offer = data
            patch = offer["patch"].encode()
            reply = b"yes"
        elif not native and op == b"approve":
            check(calls and not answered and task["write"], "unexpected action")
            data["arguments"] = json.loads(data["arguments"])
            reply = b"yes" if approve("action", **data) else b"no"
        elif native and op == b"model_failure":
            check(calls > prior_calls and not answered and not native.pending and
                  window is None and not action_cutoff and
                  type(data.get("dispatches")) is int and data["dispatches"] == calls and
                  type(data.get("run")) is int and data["run"] == run and
                  type(data.get("request")) is int and data["request"] > 0 and
                  type(data.get("can_continue")) is bool and
                  isinstance(data.get("code"), str) and re.fullmatch("[a-z_]{1,32}", data["code"]),
                  "model failure mismatch")
            # Only the previously supplied instruction permits another Run.
            # A diagnostic is not a request to retry, even for a length limit.
            proceed = (not transfer_stop and run == 1 and bool(spec.get("on_model_failure")) and
                       data["can_continue"] and calls < task["requests"] and not budget.denial())
            notify("model_failure", run=run, request=data["request"], dispatches=calls,
                   code=transfer_stop or data["code"], continuing=proceed)
            if proceed:
                run, prior_calls = 2, calls
                reply = b"continue"
            else:
                interrupted, answered = transfer_stop or "model_failure", True
                reply = b"review"
        elif native and op == b"exhausted":
            check(calls and not answered and not native.pending and
                  type(data.get("dispatches")) is int and data["dispatches"] == calls and
                  ((data["stop"] == "step_budget" and calls > prior_calls) or
                   (data["stop"] == "request_budget" and calls > prior_calls and calls == task["requests"]) or
                   (window in ("time_budget", "cost_budget") and data["stop"] == window and
                    calls < task["requests"])),
                  "budget mismatch")
            interrupted = data["stop"]
            answered = True
            notify("exhausted", **data)
            reply = b"ok"
        elif op == b"answer":
            check(calls > prior_calls and not answered and type(data.get("dispatches")) is int and data["dispatches"] == calls and
                  (not native or (window is None and not native.pending and not action_cutoff)),
                  "answer mismatch")
            answered = True
            notify("answer", **data)
            reply = b"ok"
        elif not native and op == b"verify":
            check(answered and spec["verify"] and not verified, "unexpected verification")
            verified = approve("verification", argv=spec["verify"], expected=spec["expected"],
                               timeout_ms=180000 if spec["build"] else 30000)
            reply = b"yes" if verified else b"no"
        elif not native and op == b"publish":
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
            previous = data.pop("previous", None)
            notify("result", **data)
            facts = cleanup(receive(reader, 8192, "guest"))
            check(facts["ok"] and facts["reason"] == "exited", "cleanup failed")
            if previous is not None:
                check(native and spec.get("previous_evidence") and answered and not native.pending and
                      not checked and not offer and data.get("candidate_rejected") is True and
                      data["ok"] is False and data.get("stop") == "review_failed" and
                      data.get("outcome") == "none" and data.get("started") == 0 and facts["exit"] == 1 and
                      type(data.get("posts")) is int and data["posts"] == calls, "unexpected historical revision")
                return native.prior(previous)
            check(data["ok"] is True, data.get("stop") or "worker failure")
            check(facts["exit"] == 0, "worker failure")
            check(answered and type(data.get("posts")) is int and data["posts"] == calls, "incomplete submission")
            if patch:
                check(data["outcome"] == "staged" and data["staged"] == hashlib.sha256(patch).hexdigest(),
                      "staged patch mismatch")
            elif native:
                check(data["outcome"] == "unchanged", "missing candidate")
            elif spec["verify"]:
                check(verified and data["outcome"] == ("refused" if offered else "unchanged"),
                      "verification incomplete")
            else:
                check(data["outcome"] == "none", "unexpected result")
            if native:
                check(checked and not native.pending, "missing check")
                return offer, checked, "incomplete" if interrupted else native.status(checked["verification"])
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
        if sys.argv[1:2] in (["isolated"], ["preview-inputs"]):
            sys.path.insert(0, str(BASE))
            import isolated
            host = sys.modules[__name__]
            if sys.argv[1] == "preview-inputs":
                sys.exit(isolated.run(host, sys.argv[2:], preview=True))
            sys.exit(isolated.run(host, sys.argv[2:]))
        main()
    except (Exception, KeyboardInterrupt) as exc:
        reason = str(exc) if isinstance(exc, (Stopped, ValueError)) else type(exc).__name__
        if sys.argv[1:2] == ["isolated"]:
            notify("delivery", status="incomplete", reason=reason)
        notify("stopped", reason=reason)
        sys.exit(1)
