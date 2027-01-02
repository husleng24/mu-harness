"""Unprivileged one-task Linux relay. Only run under the disposable guest supervisor."""
import base64
from collections import namedtuple
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import stat
import time
import zlib


NAME = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*(/[a-zA-Z0-9_][a-zA-Z0-9_.-]*){0,11}")
Pending = namedtuple("Pending", ("request", "name", "started", "version", "revision", "capture"))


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


class Versions:
    """Track ordered snapshots of the private tree while no candidate process runs."""

    def __init__(self, root):
        self.root = root
        self.files = None
        self.initial = self.previous = None
        self.revision = 0
        self.pending = self.after = self.receipt = None

    def begin(self, request, name):
        require(self.pending is None)
        previous = self.revision
        # This scan already checks the last published tree for drift. Keep
        # only its changes from the input, never a log of successive copies.
        capture = {} if previous and self.files is not None else None
        before = self.snapshot(capture)
        require(previous == before["revision"])
        self.pending = Pending(request, name, time.monotonic_ns(), before["version"], previous, capture)
        return before

    def sample(self, request):
        """Prepare one execution fact. Publication still requires the committed observation."""
        require(self.pending and self.pending.request == request and self.after is None
                and self.pending.name in ("bash", "apply_edits", "write_file"))
        before = self.pending.version
        self.after = self.snapshot()
        current = self.after["version"]
        same = None if before is None or current is None else before == current
        self.receipt = dict(request=request, before_equals_after=same, version=current,
                            revision=self.after["revision"])
        if current is None:
            self.receipt["version_error"] = self.after["version_error"]
        return self.receipt

    def observed(self, request, output):
        require(self.pending and self.pending.request == request)
        if self.after is not None:
            require(json.loads(output).get("workspace") == self.receipt)
            state = self.after
        else:
            # A guard rejection or log read has no mutation receipt.
            require(self.pending.name == "read_job" or not output.startswith("{"))
            state = self.snapshot()
            require(self.pending.version == state["version"])
        if self.pending.revision != state["revision"]:
            prior = self.pending
            self.previous = (dict(revision=prior.revision, version=prior.version, **prior.capture)
                             if prior.capture else None)
        state["elapsed_ms"] = (time.monotonic_ns() - self.pending.started) // 1000000
        self.pending = self.after = self.receipt = None
        return state

    def _unavailable(self, name, reason):
        # Unsupported build products can be removed by a later command.
        # Neither a partial scan nor the previous digest describes this tree.
        if self.files is not None or self.revision == 0:
            self.revision += 1
        self.files = None
        return dict(version=None, revision=self.revision, changed=[],
                    version_error=f"{name!r} {reason}")

    def snapshot(self, capture=None):
        try:
            return self._snapshot(capture)
        except PermissionError as exc:
            import errno
            # A command can leave a private artifact unreadable. Losing access
            # to the lease root or an internal resource must still stop the task.
            if exc.errno != errno.EACCES or not exc.filename or self.root not in Path(exc.filename).parents:
                raise
            return self._unavailable(str(Path(exc.filename).relative_to(self.root)), "permission denied")

    def _snapshot(self, capture):
        files = {}
        size = 0
        delta = {} if capture is not None else None
        retained = 0
        # Carry the relative prefix once per directory. Still stat and
        # hash every file, including same-size replacements between actions.
        todo = [(self.root, "")]
        while todo:
            directory, prefix = todo.pop()
            with os.scandir(directory) as entries:
                for entry in entries:
                    name = prefix + entry.name
                    if len(os.fsencode(name)) >= 256:
                        return self._unavailable(name, "exceeds the 255-byte path limit")
                    if name.count("/") >= 12:
                        return self._unavailable(name, "exceeds the 12-component path limit")
                    if not NAME.fullmatch(name):
                        return self._unavailable(name, "unsupported candidate path")
                    meta = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(meta.st_mode):
                        todo.append((entry.path, name + "/"))
                        continue
                    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                        return self._unavailable(name, "must be a single-link regular file")
                    if len(files) >= 1024:
                        return self._unavailable(name, "exceeds the 1024-file inventory limit")
                    if meta.st_size > 1048576:
                        return self._unavailable(name, "exceeds the 1048576-byte file limit")
                    size += meta.st_size
                    if size > 16777216:
                        return self._unavailable(name, "exceeds the 16777216-byte inventory limit")
                    with open(entry.path, "rb") as stream:
                        data = stream.read(meta.st_size+1)
                    mode = stat.S_IMODE(meta.st_mode)
                    if mode not in (0o600, 0o644):
                        return self._unavailable(name, f"unsupported file mode {mode:04o} (expected 0600 or 0644)")
                    require(len(data) == meta.st_size)
                    files[name] = hashlib.sha256(data).hexdigest()
                    if delta is not None and self.initial.get(name) != files[name]:
                        retained += len(data)
                        # The repository's whole-file patch must contain at
                        # least these bytes. Never retain a partial version.
                        if retained > 262144:
                            capture["error"] = "prior file contents exceed 256 KiB"
                            delta = None
                        else:
                            delta[name] = base64.b64encode(data).decode("ascii")
        if self.initial is None:
            self.initial = files
        if delta is not None:
            for name in self.initial.keys() - files.keys():
                delta[name] = None
            if delta:
                capture["delta"] = delta
        changed = [] if self.files is None else sorted(
            name for name in self.files.keys() | files.keys() if self.files.get(name) != files.get(name))
        # Re-entering a known state always needs a fresh test, even when
        # the bytes happen to match the last successful scan.
        if changed or (self.files is None and self.revision):
            self.revision += 1
        self.files = files
        version = hashlib.sha256(compact(dict(sorted(files.items())))).hexdigest()
        return dict(version=version, revision=self.revision, changed=changed)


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
        require(NAME.fullmatch(name))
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
    args = ["--workspace", "/lease/source", "--allow-read", "--model", opts["model"],
            "--requests", str(opts["requests"]), "--steps", str(opts["steps"])]
    if spec.get("isolated"):
        require(build and opts["write"] and opts["model"] == "deepseek-flash")
        args = ["--isolated", "--provider", "deepseek", "--memory", "native", *args]
    else:
        args += ["--provider", "stdio", "--memory-keep-groups", str(opts["keep"])]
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
            seq = external = 0
            versions = Versions(Path("/lease/slot/workspace")) if spec.get("isolated") else None
            while True:
                seq += 1
                value = line(worker.stdout, (8 << 20) + 128 if versions else 2 << 20)
                number, op, body = value.split(b" ", 2)
                require(number == str(seq).encode())
                if versions and op in (b"begin", b"sample", b"observed", b"checked"):
                    data = json.loads(body)
                    require("populated 0" in Path("/sys/fs/cgroup/mu/candidate/cgroup.events").read_text().splitlines())
                    if op == b"sample":
                        # Guest-only exchange before Host publication. It consumes
                        # no controller sequence number or model dispatch.
                        sample = versions.sample(data)
                        worker.stdin.write(number + b" " + compact(sample) + b"\n")
                        worker.stdin.flush()
                        continue
                    if op == b"begin":
                        state = versions.begin(data["request"], data["name"])
                    elif op == b"observed":
                        state = versions.observed(data["request"], data["output"])
                    else:
                        previous = versions.revision
                        state = versions.snapshot()
                        require(not versions.pending and state["version"] is not None and previous == state["revision"])
                    body = compact(dict(data, **state))
                external += 1
                prefix = nonce + b" " + str(external).encode() + b" "
                if op == b"finish":
                    result = json.loads(body)
                    rc = worker.wait(timeout=5)
                    require((rc == 0) == result["ok"] and not worker.stdout.read(1))
                    result["diagnostic"] = worker.stderr.read(4096).decode("utf-8", "replace")
                    if (versions and spec.get("previous_evidence") and result.get("candidate_rejected")
                            and versions.previous and not versions.pending):
                        result["previous"] = versions.previous
                    if result["ok"] and result["outcome"] == "staged":
                        with open("/lease/delivery/change.patch", "rb") as f:
                            patch = f.read(262145)
                        require(len(patch) <= 262144)
                        result["staged"] = hashlib.sha256(patch).hexdigest()
                    put(prefix + op + b" " + compact(result))
                    return rc
                require(op in (b"approve", b"verify", b"model", b"answer", b"publish") or
                        (versions and op in (b"window", b"begin", b"observed", b"checked", b"exhausted", b"model_failure")))
                put(prefix + op + b" " + body)
                reply = line(sys.stdin.buffer, 1048640)
                require(reply.startswith(prefix))
                worker.stdin.write(number + b" " + reply[len(prefix):] + b"\n")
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
