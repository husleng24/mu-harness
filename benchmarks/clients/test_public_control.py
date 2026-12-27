"""Test the separate, offline-only client export without a guest."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import public_control as control


class PublicControl(unittest.TestCase):
    def test_export_matches_pinned_sources_and_has_no_private_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            control.export(folder)
            files = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
            for path in files:
                self.assertFalse(path.startswith(("docs/", ".git/")))
                self.assertNotIn(Path(path).name, {"approval.json", "manifest.json", "transport.py",
                                                    "requests.sqlite3", "results.jsonl", "test_goal.py"})
            self.assertIn("benchmarks/clients/guest.py", files)
            self.assertIn("benchmarks/clients/attempt.c", files)
            self.assertIn("benchmarks/clients/attempt_wire.py", files)
            self.assertNotIn("benchmarks/goal/attempt.py", files)
            self.assertIn("benchmarks/clients/runner_fixture.py", files)
            lock = json.loads((folder/"benchmarks/clients/sources.json").read_bytes())
            self.assertEqual(set(lock), {"mu-a", "mu-b"})
            # The runner receives source bytes and modes, never a Git history.
            self.assertEqual([row["count"] for row in lock.values()], [229, 238])
            self.assertEqual([row["digest"] for row in lock.values()],
                             ["de610068e2fe3c51b50412e8a9f475e2dd1a83255854c33d4dc4b3dbbec6fed7",
                              "7ec90bcce1f769d759a6cd6e54c22c5229c40f2dda55c9296ca3509bbd4b3a98"])
            package = folder/"benchmarks/clients"
            subprocess.run([sys.executable, "-IB", package / "preflight.py", "--help"],
                           stdout=subprocess.DEVNULL, check=True)

            def inspect():
                return subprocess.run([sys.executable, "-IB", "-c",
                  "import sys; sys.path.insert(0,'.'); import preflight; "
                  "preflight.probes(type('Sink', (), {'add':lambda *args: None})())"],
                  cwd=package, capture_output=True)
            self.assertEqual(inspect().returncode, 0)
            (package/"sources/mu-b/CMakeLists.txt").write_text("changed")
            self.assertNotEqual(inspect().returncode, 0)
            with self.assertRaises(FileExistsError):
                control.export(folder)


if __name__ == "__main__":
    unittest.main()
