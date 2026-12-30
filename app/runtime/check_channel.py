"""Trusted Linux supervisor side of mu run --check-fd. No shell or sandbox here."""
import socket
import struct
import time

TOKEN_BYTES = 16
OUTPUT_LIMIT = 65536


def confirm(channel, packet, *, identity, timeout_ms, cwd, command, version, current, isolated):
    """Handle one packet against an independently approved, single-use check.

    Pin identity (device, inode), cwd, command, timeout and version at approval.
    current() must freshly identify the same input. isolated() takes no packet
    data. Its context manager must isolate the approved input and command,
    yield (normal_exit, stdout_bytes, stderr_bytes) only after complete drain
    and raise on any uncertainty, including teardown. Bound both callbacks
    and socket I/O. On any exception close the channel and reconcile. Never
    resend. The caller owns exclusion, authorization and sandbox enforcement.
    """
    deadline = time.monotonic() + timeout_ms / 1000
    argv = ["/bin/bash", "--noprofile", "--norc", "-o", "pipefail", "-c", "--", command]
    fields = ["mu-check-1", *map(str, identity), str(timeout_ms), cwd, *argv, ""]
    if any("\0" in field for field in fields) or packet[TOKEN_BYTES:] != "\0".join(fields).encode():
        raise ValueError("check does not match approval")
    if not version or current() != version or time.monotonic() >= deadline:
        raise ValueError("stale check input")
    with isolated() as result:
        code, out, err = result
    if type(code) is not int or not 0 <= code <= 255 or not isinstance(out, bytes) or not isinstance(err, bytes):
        raise ValueError("unconfirmed check exit")
    if len(out) + len(err) > OUTPUT_LIMIT:
        raise ValueError("oversized check output")
    # Do not acknowledge a normal exit until teardown has also succeeded.
    if current() != version or time.monotonic() >= deadline:
        raise ValueError("stale check result")
    reply = packet[:TOKEN_BYTES] + b"CLEAN" + struct.pack("!BII", code, len(out), len(err)) + out + err
    if channel.send(reply, socket.MSG_DONTWAIT) != len(reply):
        raise OSError("incomplete check response")
