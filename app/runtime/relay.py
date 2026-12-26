"""Unprivileged one-task Linux relay. Only run under the disposable guest supervisor."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import zlib


def require(condition):
    if not condition:
        raise ValueError("invalid restricted exchange")


def compact(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def line(stream, limit):
    data = stream.readline(limit + 1)
    require(0 < len(data) <= limit and data.endswith(b"\n"))
    return data[:-1]


def put(data):
    sys.stdout.buffer.write(data + b"\n")
    sys.stdout.buffer.flush()


def inputs(build):
    put(b"READY")
    header = line(sys.stdin.buffer, 112)
    require(re.fullmatch(rb"[0-9a-f]{32} [0-9a-f]{64}", header))
    nonce, expected = header.split()
    if Path("/authorized.input").is_file():
        with open("/authorized.input", "rb") as stream:
            content = stream.read(24 * 1024 * 1024)
            require(len(content) < 24 * 1024 * 1024)
    else:
        # Linux clients stream one bounded compressed snapshot over the
        # private socket. A missing block invalidates the entire upload.
        packed = bytearray()
        while True:
            put(b"NEXT " + str(len(packed)).encode())
            block = line(sys.stdin.buffer, 32769)
            if not block:
                break
            packed.extend(base64.b64decode(block, validate=True))
            require(len(packed) <= 24 * 1024 * 1024)
        decoder = zlib.decompressobj()
        content = decoder.decompress(packed, 24 * 1024 * 1024)
        require(decoder.eof and not decoder.unused_data)
    require(hashlib.sha256(content).hexdigest().encode() == expected)
    data = json.loads(content)
    spec = data["spec"]
    require(spec["build"] is build and len(data["contents"]) == len(spec["files"]))
    require(0 < len(spec["files"]) <= (1024 if build else 64))
    size = 0
    for (name, editable), encoded in zip(spec["files"], data["contents"]):
        require(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*(/[a-zA-Z0-9_][a-zA-Z0-9_.-]*){0,11}", name))
        require(len(name) < 256 and type(editable) is bool)
        raw = base64.b64decode(encoded, validate=True)
        size += len(raw)
        require(len(raw) <= (1048576 if build and not editable else 262144))
        require(size <= (16777216 if build else 524288))
        path = Path("/lease/source") / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(raw)
    opts = data["task"]
    args = ["--workspace", "/lease/source", "--allow-read", "--provider", "stdio",
            "--model", opts["model"], "--requests", str(opts["requests"]),
            "--steps", str(opts["steps"]), "--memory-keep-groups", str(opts["keep"])]
    if opts["write"]:
        args += ["--allow-write", "--allow-exec", "--command-timeout-ms", str(opts["timeout"])]
    if opts["search"]:
        args += ["--allow-search"]
    if opts["tokens"]:
        args += ["--max-tokens", str(opts["tokens"])]
    if opts["effort"]:
        args += ["--reasoning-effort", opts["effort"]]
    return nonce, spec, args + ["--", opts["text"]]


def execute(nonce, spec, args):
    command = ["/tmp/build/mu-repository-worker", *args]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}) as worker:
        try:
            worker.stdin.write(compact(spec) + b"\n")
            worker.stdin.flush()
            seq = 0
            while True:
                seq += 1
                value = line(worker.stdout, 2 * 1024 * 1024)
                number, op, body = value.split(b" ", 2)
                require(number == str(seq).encode())
                prefix = nonce + b" " + number + b" "
                if op == b"finish":
                    result = json.loads(body)
                    rc = worker.wait(timeout=5)
                    require((rc == 0) == result["ok"] and not worker.stdout.read(1))
                    result["diagnostic"] = worker.stderr.read(4096).decode("utf-8", "replace")
                    if result["ok"] and result["outcome"] == "staged":
                        with open("/lease/delivery/change.patch", "rb") as f:
                            patch = f.read(262145)
                        require(len(patch) <= 262144)
                        result["staged"] = hashlib.sha256(patch).hexdigest()
                    put(prefix + op + b" " + compact(result))
                    return rc
                require(op in (b"approve", b"verify", b"model", b"answer", b"publish"))
                put(nonce + b" " + value)
                reply = line(sys.stdin.buffer, 1048640)
                require(reply.startswith(prefix))
                worker.stdin.write(reply[len(nonce) + 1:] + b"\n")
                worker.stdin.flush()
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.wait()


if __name__ == "__main__":
    require(os.getuid() == os.getgid() == 1001 and not os.getgroups() and Path.cwd() == Path("/lease"))
    require(sys.argv[1:] in (["build"], ["small"]))
    os.umask(0o077)
    sys.exit(execute(*inputs(sys.argv[1] == "build")))
