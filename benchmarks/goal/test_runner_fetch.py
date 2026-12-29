"""No network or programs. The download boundary supplies only synthetic fixtures."""
import gzip
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner_fetch as runner


def sha(data):
    return hashlib.sha256(data).hexdigest()


class RunnerFetch(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("sys.stdout", new_callable=io.StringIO))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.folder = self.base / "private"
        self.folder.mkdir(mode=0o700)
        self.payload = b"unpacked"
        self.layer = gzip.compress(self.payload)
        self.config = json.dumps(dict(os="linux", architecture="amd64",
                                      rootfs=dict(type="layers", diff_ids=["sha256:"+sha(self.payload)]))).encode()
        self.manifest = json.dumps(dict(schemaVersion=2,
            config=dict(digest="sha256:"+sha(self.config), size=len(self.config)),
            layers=[dict(size=len(self.layer), digest="sha256:"+sha(self.layer), mediaType="test.gzip")])).encode()
        self.source = self.base / "source.json"
        tasks = json.loads(runner.images.SOURCE.read_bytes())["diagnostic"]
        for task in tasks.values():
            task["expected_image_sha256"] = sha(self.config)
        self.source.write_text(json.dumps(dict(diagnostic=tasks, archive_sha256=sha(b"archive"))))
        self.enterContext(patch.object(runner.images, "SOURCE", self.source))
        lock = self.base / "alpine.lock"
        self.inputs = [line.split()[1] for line in runner.ALPINE_LOCK.read_text().splitlines()]
        lock.write_text("".join(sha(b"fixture")+"  "+n+"\n" for n in self.inputs))
        self.enterContext(patch.object(runner, "ALPINE_LOCK", lock))
        data = io.BytesIO()
        with tarfile.open(mode="w:gz", fileobj=data) as package:
            member = tarfile.TarInfo("crane")
            member.size = 4
            package.addfile(member, io.BytesIO(b"tool"))
        self.crane_archive = data.getvalue()
        self.enterContext(patch.object(runner, "CRANE_SHA", sha(self.crane_archive)))
        self.enterContext(patch.object(runner.images.shutil, "disk_usage", return_value=type("Size", (), {"free": 1<<35})))
        self.pace = self.enterContext(patch.object(runner.time, "sleep"))
        self.calls = self.enterContext(patch.object(runner.subprocess, "run", side_effect=self.download))

    def download(self, args, *, env, stdout, stderr, check, timeout, stdin=None):
        self.assertEqual(set(env), {"PATH", "HOME"})
        self.assertEqual(list(Path(env["HOME"]).iterdir()), [] if args[1] != "blob" else [Path(stdout.name)])
        self.assertEqual(stderr, runner.subprocess.PIPE)
        self.assertTrue(check and timeout > 0)
        if args[0] == "/usr/bin/curl":
            self.assertEqual(args[1], "-q")
            self.assertTrue(args[-1].startswith("https://"))
            if "go-containerregistry" in args[-1]:
                raw = self.crane_archive
            elif "codeload.github.com" in args[-1]:
                raw = b"archive"
            else:
                raw = b"fixture"
        else:
            self.assertEqual(Path(args[0]), self.folder / "crane")
            raw = {"manifest": self.manifest, "config": self.config, "blob": self.layer}[args[1]]
        stdout.write(raw)

    def test_only_pinned_inputs_and_verified_shared_layers(self):
        runner.prepare(self.folder)
        self.assertEqual(set(p.name for p in self.folder.iterdir()), {"inputs", "cache", "crane", "archive.tar.gz"})
        self.assertEqual(sorted(p.name for p in (self.folder / "inputs").iterdir()), sorted(self.inputs))
        self.assertEqual((self.folder / "crane").read_bytes(), b"tool")
        self.assertTrue((self.folder / "crane").stat().st_mode & 0o100)
        self.assertEqual((self.folder / "cache" / sha(self.layer)).read_bytes(), self.layer)
        self.assertEqual(self.calls.call_count, 10+2+6+1)
        self.assertEqual([c.args for c in self.pace.call_args_list], [(1,)]*7)

    def test_never_reuse_or_overwrite_inputs(self):
        for path in (Path("relative"), self.base):
            with self.assertRaises(ValueError):
                runner.prepare(path)
        self.folder.chmod(0o755)
        with self.assertRaises(ValueError):
            runner.prepare(self.folder)
        self.calls.assert_not_called()

    def test_unverified_release_is_never_executed(self):
        self.crane_archive += b"bad"
        with self.assertRaisesRegex(ValueError, "digest"):
            runner.prepare(self.folder)
        self.assertFalse((self.folder / "crane").exists())
        self.assertTrue(all(c.args[0][0] == "/usr/bin/curl" for c in self.calls.call_args_list))

    def test_non_d_input_rejected_before_download(self):
        source = json.loads(self.source.read_bytes())
        source["diagnostic"]["other"] = {}
        self.source.write_text(json.dumps(source))
        with self.assertRaises(ValueError):
            runner.prepare(self.folder)
        self.calls.assert_not_called()

    def test_backoff_only_affects_public_reads_and_discards_partial_bytes(self):
        limited = {"manifest", "blob"}

        def attempt(args, **kwargs):
            if args[1] in limited:
                limited.remove(args[1])
                kwargs["stdout"].write(b"interrupted")
                raise runner.subprocess.CalledProcessError(1, args, stderr=b"TOOMANYREQUESTS")
            self.download(args, **kwargs)

        self.calls.side_effect = attempt
        self.assertEqual(runner.prepare(self.folder), 1)
        self.assertEqual(self.calls.call_count, 21)
        self.assertEqual([c.args for c in self.pace.call_args_list].count((15,)), 2)

    def test_backoff_is_bounded_and_does_not_cover_other_errors(self):
        for message, count in [(b"TOOMANYREQUESTS", 4), (b"denied", 1)]:
            self.calls.reset_mock()
            self.calls.side_effect = runner.subprocess.CalledProcessError(1, [], stderr=message)
            with self.assertRaises(runner.subprocess.CalledProcessError):
                runner.images.public_read(["crane", "manifest"], self.folder, io.BytesIO(), 180)
            self.assertEqual(self.calls.call_count, count)

    def test_bad_image_layer_never_published(self):
        expected = sha(self.layer)
        self.layer = b"x" * len(self.layer)
        with self.assertRaisesRegex(ValueError, "compressed layer"):
            runner.prepare(self.folder)
        self.assertFalse((self.folder / "cache" / expected).exists())

    def test_registry_error_exposes_only_categories(self):
        self.calls.side_effect = runner.subprocess.CalledProcessError(
            1, ["redacted"], stderr=b"403 DENIED token https://example.org/hidden")
        with patch("sys.stdout", new_callable=io.StringIO) as output, self.assertRaises(SystemExit):
            runner.main([str(self.folder)])
        self.assertIn("403", output.getvalue())
        self.assertIn("denied", output.getvalue())
        self.assertNotIn("hidden", output.getvalue())

    def test_cli_failure_does_not_echo_download_errors(self):
        self.calls.side_effect = OSError("raw provider output")
        with self.assertRaises(SystemExit) as stop:
            runner.main([str(self.folder)])
        self.assertNotIn("raw provider output", str(stop.exception))


if __name__ == "__main__":
    unittest.main()
