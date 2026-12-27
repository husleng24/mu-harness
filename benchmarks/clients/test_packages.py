"""Use tiny synthetic tarballs to exercise the two offline Linux package sets."""
import base64
import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import preflight


class Image(dict):
    def add(self, path, mode, data):
        self[path] = (mode, data)


class Packages(unittest.TestCase):
    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.folder = Path(private.name)
        self.arm = self.archives("arm64", "aarch64")
        self.arm["@earendil-works/pi-coding-agent"] = self.pack("pi", "1.12.0", "dist/bundle/cli.js", b"cli")
        self.x64 = self.archives("x64", "x86_64")
        self.select = patch.object(preflight, "HERE", self.folder)
        self.select.start()
        self.addCleanup(self.select.stop)

    def pack(self, key, version, name, data):
        path = self.folder / (key + ".tgz")
        with tarfile.open(path, "w:gz") as stream:
            member = tarfile.TarInfo("package/" + name)
            member.size, member.mode = len(data), 0o755
            stream.addfile(member, io.BytesIO(data))
        raw = path.read_bytes()
        return dict(url="https://registry.npmjs.org/" + path.name, version=version, size=len(raw),
                    sha256=hashlib.sha256(raw).hexdigest(),
                    integrity="sha512-" + base64.b64encode(hashlib.sha512(raw).digest()).decode())

    def archives(self, cpu, arch):
        return {"node-linux-" + cpu: self.pack("node" + cpu, "24.21.0", "bin/node", cpu.encode()),
                "@openai/codex": self.pack("codex" + cpu, "0.180.0-linux-" + cpu,
                                           "vendor/" + arch + "-unknown-linux-musl/bin/codex", arch.encode())}

    def load(self, **kwargs):
        (self.folder / "packages.json").write_text(json.dumps(self.arm))
        (self.folder / "packages-x86_64.json").write_text(json.dumps(self.x64))
        image = Image()
        with contextlib.redirect_stdout(io.StringIO()):
            preflight.packages(self.folder, image, **kwargs)
        return image

    def test_same_shared_client_and_paths_distinct_binaries(self):
        arm = self.load()
        self.assertEqual(self.load(arch="aarch64"), arm)
        x64 = self.load(arch="x86_64")
        self.assertEqual(set(arm), set(x64))
        for image, cpu, arch in [(arm, b"arm64", b"aarch64"), (x64, b"x64", b"x86_64")]:
            self.assertEqual(image["clients/bin/node"], (0o100755, cpu))
            self.assertEqual(image["clients/codex/bin/codex"], (0o100755, arch))
            self.assertEqual(image["clients/pi/dist/bundle/cli.js"], (0o100755, b"cli"))

    def test_wrong_architecture_does_not_load_default_packages(self):
        with self.assertRaises(ValueError):
            self.load(arch="amd64")
        self.x64["@openai/codex"] = dict(self.arm["@openai/codex"], version="0.180.0-linux-x64")
        with self.assertRaises(ValueError):
            self.load(arch="x86_64")

    def test_overlay_cannot_replace_shared_inputs_or_change_versions(self):
        for name in ("@openai/codex", "node-linux-x64"):
            entry = self.x64[name]
            self.x64[name] = dict(entry, version="other")
            with self.assertRaises(ValueError):
                self.load(arch="x86_64")
            self.x64[name] = entry
        self.x64["@earendil-works/pi-coding-agent"] = self.arm["@earendil-works/pi-coding-agent"]
        with self.assertRaises(ValueError):
            self.load(arch="x86_64")

    def test_x64_archive_still_needs_both_digests(self):
        for field in ("sha256", "integrity"):
            entry = self.x64["node-linux-x64"]
            self.x64["node-linux-x64"] = dict(entry, **{field: "bad"})
            with self.assertRaises(ValueError):
                self.load(arch="x86_64")
            self.x64["node-linux-x64"] = entry


if __name__ == "__main__":
    unittest.main()
