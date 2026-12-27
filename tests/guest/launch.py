"""Pack pinned Linux guest inputs. The standalone suite uses arm64."""

import argparse
import hashlib
import io
import json
import lzma
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
KERNEL = "ee66670649107e2efe319a436c9b9caf84b093d471f73577d54292e5c081b80b"
RUNTIME = {
    "bubblewrap-0.12.0-r0.apk": "b462e8a98f67ffb3fdc714d3c8ee0663cced8bf45c92b574a945effa854cdbbb",
    "musl-1.2.5-r13.apk": "d616c430bcbe0bf452b7f6ea2669f2cad14e85644a7599f4f495115d021742ef",
    "libcap2-2.78-r0.apk": "de209aee8b76946849bff6bd97151c6af20889be5a96a2e28f9899255e252e3f",
}
AMD64_RUNTIME = {
    "bubblewrap-0.12.0-r0.apk": "614479055804640f5f161358ec9d2043f6bb332776facdce8d9b630bfbeea2e5",
    "musl-1.2.5-r13.apk": "359890bc7c4dc5fee7a85192de60a471c987e4664767288578beca60a44db2c8",
    "libcap2-2.78-r0.apk": "9850759bbb16f1ff6d1a49dc99947ef1401e1c10e5ca24f8380e69ba19f077c9",
}
USER_LINE = b"/* Local fixture customization. */\n"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checked(path, sha256, size=None):
    data = path.read_bytes()
    if digest(data) != sha256 or size is not None and len(data) != size:
        raise ValueError(f"Unexpected input: {path.name}")
    return data


def deb_payload(data):
    """Debian packages are ar archives. Only unpack the data member in memory."""
    if not data.startswith(b"!<arch>\n"):
        raise ValueError("Expected a Debian package")
    offset = 8
    while offset + 60 <= len(data):
        header = data[offset:offset + 60]
        size = int(header[48:58])
        offset += 60
        if header.startswith(b"data.tar.xz"):
            return lzma.decompress(data[offset:offset + size])
        offset += size + size % 2
    raise ValueError("Missing data member")


class Initramfs:
    """Write Linux newc without creating device nodes or unpacking links on the host."""

    def __init__(self, stream):
        self.stream = stream
        self.seen = set()

    def add(self, name, mode, data=b"", major=0, minor=0):
        # The fixed system configuration takes precedence over package defaults.
        # Merged-/usr packages also share directories.
        if name in self.seen:
            return
        if any(part in ("", ".", "..") for part in name.split("/")):
            raise ValueError(f"Invalid archive path: {name!r}")
        if "/" in name:
            self.add(name.rsplit("/", 1)[0], stat.S_IFDIR | 0o755)
        self.seen.add(name)
        raw = name.encode() + b"\0"
        fields = (len(self.seen), mode, 0, 0, 1, 0, len(data), 0, 0, major, minor, len(raw), 0)
        self.stream.write(b"070701" + b"".join(b"%08x" % i for i in fields) + raw)
        self.stream.write(b"\0" * (-self.stream.tell() % 4))
        self.stream.write(data)
        self.stream.write(b"\0" * (-len(data) % 4))

    def package(self, data, apk=False):
        with tarfile.open(fileobj=io.BytesIO(data), ignore_zeros=apk) as archive:
            for member in archive:
                name = member.name.removeprefix("./").rstrip("/")
                if name in ("", ".") or (apk and name.startswith(".")):
                    continue
                if name.startswith(("usr/share/doc/", "usr/share/man/", "usr/share/info/",
                                    "usr/share/locale/", "usr/share/lintian/", "usr/lib/debug/")):
                    continue
                if name.startswith(("lib/", "bin/", "sbin/")):
                    name = "usr/" + name
                if member.isdir():
                    self.add(name, stat.S_IFDIR | member.mode)
                elif member.issym():
                    self.add(name, stat.S_IFLNK | 0o777, member.linkname.encode())
                elif member.isfile() or member.islnk():
                    self.add(name, stat.S_IFREG | (member.mode & 0o777), archive.extractfile(member).read())
                else:
                    raise ValueError(name)

    def system(self, inputs, runtime, *, arch="aarch64"):
        if arch == "x86_64":
            lock, packages = HERE / "amd64/debian.lock", AMD64_RUNTIME
        elif arch == "aarch64":
            lock, packages = HERE / "debian-arm64.lock", RUNTIME
        else:
            raise ValueError("Unknown Linux guest architecture")
        for directory in ("proc", "sys", "dev", "tmp", "root", "var", "run", "etc", "mnt"):
            self.add(directory, stat.S_IFDIR | 0o755)
        for link, target in {"bin": "usr/bin", "sbin": "usr/sbin", "lib": "usr/lib",
                             "usr/bin/sh": "dash", "usr/bin/cc": "gcc", "usr/bin/awk": "gawk",
                             "usr/bin/pkg-config": "pkgconf", "usr/bin/setpriv": "busybox",
                             "usr/bin/mount": "busybox", "usr/bin/umount": "busybox"}.items():
            self.add(link, stat.S_IFLNK | 0o777, target.encode())
        self.add("dev/console", stat.S_IFCHR | 0o600, major=5, minor=1)
        self.add("etc/passwd", 0o100644, b"root:x:0:0:root:/root:/bin/sh\nmu:x:1000:1000:mu:/tmp/home:/bin/bash\n")
        self.add("etc/group", 0o100644, b"root:x:0:\nmu:x:1000:\n")
        self.add("etc/hosts", 0o100644, b"127.0.0.1 localhost\n::1 localhost\n")
        self.add("etc/nsswitch.conf", 0o100644, b"passwd: files\ngroup: files\nhosts: files\n")
        for line in lock.read_text().splitlines():
            package, size, expected, _ = line.split()
            self.package(deb_payload(checked(inputs / "deb" / (package + ".deb"), expected, int(size))))
        if runtime:
            for name, sha256 in packages.items():
                self.package(checked(runtime / name, sha256), apk=True)

    def finish(self):
        self.add("TRAILER!!!", 0)
        self.stream.write(b"\0" * (-self.stream.tell() % 512))


def git(*arguments, data=None):
    return subprocess.check_output(["git", "--no-replace-objects", *arguments],
                                   cwd=HERE.parents[1], input=data)


def snapshot(revision, case):
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Specify a full Git commit ID")
    if git("cat-file", "-t", revision) != b"commit\n":
        raise ValueError("Expected a Git commit")
    listing = git("ls-tree", "-r", "-z", revision).split(b"\0")[:-1]
    files = {}
    objects = []
    for record in listing:
        entry, name = record.split(b"\t", 1)
        mode, kind, oid = entry.split()
        if kind != b"blob" or mode not in (b"100644", b"100755"):
            raise ValueError(f"Unsupported source type: {name!r}")
        objects.append((name.decode(), int(mode, 8), oid))
    requests = b"".join(oid + b"\n" for _, _, oid in objects)
    data = io.BytesIO(git("cat-file", "--batch", data=requests))
    for name, mode, oid in objects:
        actual, kind, size = data.readline().split()
        blob = data.read(int(size))
        if actual != oid or kind != b"blob" or data.read(1) != b"\n":
            raise ValueError(f"Invalid blob for {name}")
        files[name] = (mode, blob)
    if case != "clean":
        mode, current = files["tests/check.h"]
        old = files["tests/coding/fixtures/check-a5a4389.h"][1]
        fixed = old.replace(b"#ifdef __APPLE__", b"#ifndef MU_TEST_TMP\n#ifdef __APPLE__")
        fixed = fixed.replace(b"#endif\n\n/* Unlike", b"#endif\n#endif\n\n/* Unlike")
        if fixed != current or fixed == old:
            raise ValueError("Unexpected R28 inputs")
        files["tests/check.h"] = mode, USER_LINE + (old if case == "defect" else fixed)
    return files


def pack(options, directory):
    files = snapshot(options.revision, options.case)
    manifest = {path: [mode, len(data), digest(data)] for path, (mode, data) in files.items()}
    encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    print("SOURCE", options.revision, options.case, len(files), sum(row[1] for row in manifest.values()),
          "manifest_sha256", digest(encoded), flush=True)
    directory.mkdir(mode=0o700)
    (directory / "kernel").write_bytes(checked(options.inputs / "kernel", KERNEL))
    (directory / "manifest.json").write_bytes(encoded)
    with (directory / "initrd.cpio").open("xb") as stream:
        image = Initramfs(stream)
        image.system(options.inputs, options.runtime_inputs)
        # The repository cancellation fixture runs "setsid sleep 30". Without
        # this applet a missing command can be mistaken for a completed child.
        if options.suite.startswith("repository") or options.job:
            image.add("usr/bin/setsid", stat.S_IFLNK | 0o777, b"busybox")
        for path, (mode, data) in files.items():
            image.add("src/" + path, mode, data)
        if getattr(options, "baseline_source", None):
            for path, (mode, data) in snapshot(options.baseline_source, "clean").items():
                image.add("baseline/" + path, mode, data)
        image.add("manifest.json", 0o100644, encoded)
        image.add("init", 0o100755, (HERE / "init").read_bytes())
        image.add("worker.py", 0o100644, (HERE / "worker.py").read_bytes())
        image.add("job", 0o100755, (options.job or HERE / "verify.sh").read_bytes())
        image.add("suite", 0o100644, (options.suite + "\n" + options.case + "\n").encode())
        if options.guest_root or options.suite.startswith("repository"):
            image.add("privileged", 0o100600)
        if options.stdio:
            image.add("stdio", 0o100600)
        image.finish()
    with (directory / "initrd.cpio").open("rb") as stream:
        print("INITRD", hashlib.file_digest(stream, "sha256").hexdigest(), flush=True)


def command():
    accel = "hvf" if platform.system() == "Darwin" else "kvm"
    return ["qemu-system-aarch64", "-accel", accel, "-machine", "virt,highmem=off",
            "-cpu", "host", "-smp", "4", "-m", "3072", "-nodefaults", "-no-reboot",
            "-display", "none", "-serial", "stdio", "-nic", "none", "-kernel", "kernel",
            "-initrd", "initrd.cpio", "-append", "console=ttyAMA0 rdinit=/init loglevel=0 panic=1"]


def run(directory, timeout):
    try:
        result = subprocess.run(command(), cwd=directory, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
                                env={"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C"})
    except subprocess.TimeoutExpired as error:
        print((error.stdout or b"").decode("utf-8", "replace").replace("\r", ""), end="")
        raise SystemExit("Guest deadline exceeded") from error
    output = result.stdout.decode("utf-8", "replace").replace("\r", "")
    print(output, end="", flush=True)
    if result.returncode or re.findall(r"^GUEST_EXIT=.*$", output, re.M) != ["GUEST_EXIT=0"]:
        raise SystemExit("Guest failed or stopped before reporting completion")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--runtime-inputs", type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--baseline-source", help="Separate read-only Git revision for a trusted guest job")
    parser.add_argument("--case", choices=["clean", "defect", "fixed"], default="clean")
    tasks = parser.add_mutually_exclusive_group()
    tasks.add_argument("--suite", default="release", choices=["release", "baseline", "tools", "store",
                                                           "environment", "repository", "repository-store"])
    tasks.add_argument("--job", type=Path, help="Trusted guest script with shebang, run from /src")
    parser.add_argument("--guest-root", action="store_true", help="Run the trusted setup script as guest root")
    parser.add_argument("--image", type=Path, help="Create this new image directory instead of booting it")
    parser.add_argument("--stdio", action="store_true", help="Route the raw guest console to the supplied job")
    parser.add_argument("--timeout", type=int, default=600)
    options = parser.parse_args()
    if options.baseline_source and not options.job:
        parser.error("--baseline-source requires an explicit test job")
    if options.guest_root and not options.job:
        parser.error("--guest-root requires an explicit trusted --job")
    if options.stdio and not (options.image and options.job):
        parser.error("--stdio requires --job and --image")
    if options.suite.startswith("repository") and not options.runtime_inputs:
        parser.error("repository checks require --runtime-inputs")
    if options.suite != "release" and options.case != "clean":
        parser.error("Use --case only with the Release fixture or a custom --job")
    if options.timeout <= 0:
        parser.error("A positive timeout in seconds is required")
    if options.image:
        if options.image.exists() or options.image.is_symlink():
            parser.error("The image directory must not already exist")
        # A failed image build must not leave a bootable partial image.
        with tempfile.TemporaryDirectory(dir=options.image.parent) as temp:
            directory = Path(temp) / "guest"
            pack(options, directory)
            options.image.mkdir(mode=0o700)
            for name in ("manifest.json", "kernel", "initrd.cpio"):
                (directory / name).rename(options.image / name)
        return
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp) / "guest"
        pack(options, directory)
        run(directory, options.timeout)


if __name__ == "__main__":
    main()
