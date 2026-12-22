"""Describe parsed run options without credentials, workspace reads or execution."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class Describe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.root), "LANG": "C.UTF-8"}
        for key in ("ASAN_OPTIONS", "UBSAN_OPTIONS"):
            if key in os.environ:
                self.env[key] = os.environ[key]
        # A provider open must reject this credential location. A context load
        # must reject this rules file. Neither may happen for --describe.
        self.env["MU_AUTH_DIR"] = "relative-not-allowed"
        (self.root / "AGENTS.md").write_bytes(b"must-not-be-read\x00")
        self.base = [str(BINARY), "run", "--model", "describe-only", "--workspace", str(self.root),
                     "--allow-read", "--requests", "20", "--describe"]

    def run_cli(self, *extra, expected=0):
        result = subprocess.run([*self.base, *extra, "--", "PRIVATE_TASK_MARKER"],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                env=self.env, timeout=5)
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assertNotIn("PRIVATE_TASK_MARKER", result.stdout + result.stderr)
        self.assertNotIn("must-not-be-read", result.stdout + result.stderr)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["AGENTS.md"])
        if expected == 0:
            self.assertEqual(result.stderr, "")
            self.assertEqual(len(result.stdout.splitlines()), 1)
            self.assertNotIn(str(self.root), result.stdout)
            return json.loads(result.stdout)
        self.assertEqual(result.stdout, "")

    @unittest.skipUnless(sys.platform.startswith("linux"), "File-open monitoring uses Linux inotify")
    def test_rules_are_not_opened(self):
        libc = ctypes.CDLL(None, use_errno=True)
        libc.inotify_init1.argtypes = [ctypes.c_int]
        libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        monitor = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        self.assertGreaterEqual(monitor, 0)
        self.addCleanup(os.close, monitor)
        self.assertGreaterEqual(libc.inotify_add_watch(monitor, os.fsencode(self.root / "AGENTS.md"), 0x20), 0)
        self.run_cli()
        with self.assertRaises(BlockingIOError):
            os.read(monitor, 4096)

    def test_default_and_native(self):
        value = self.run_cli()
        self.assertEqual(value["schema"], 1)
        self.assertFalse(value["runtime_validated"])
        self.assertEqual((value["entrypoint"], value["provider"], value["model"]),
                         ("run", "codex", "describe-only"))
        self.assertEqual((value["configured_requests"], value["steps_per_run"]), (20, 8))
        self.assertEqual(value["memory"], dict(policy="decision", trigger_groups=0,
                                             keep_groups=2, lookup_after_projection=True))
        self.assertEqual(value["public_history"], dict(records=128, bytes=524288))
        self.assertEqual((value["actions_per_batch"], value["action_bytes"]), (8, 65536))
        self.assertEqual(value["effect_approval"], "per_action_terminal")
        self.assertFalse(value["sandbox"])
        self.assertIsNone(value["max_output_tokens"])
        self.assertIsNone(value["reasoning_effort"])
        self.assertTrue(value["tool_selection"]["read"])
        self.assertFalse(value["tool_selection"]["exec"])
        native = self.run_cli("--memory", "keep", "--steps", "64")
        self.assertEqual(native["memory"], dict(policy="keep", trigger_groups=0,
                                              keep_groups=0, lookup_after_projection=False))
        self.assertEqual(native["public_history"], value["public_history"])

    def test_capacity_and_checkpoint(self):
        small = self.run_cli("--steps", "64")
        self.assertEqual(small["public_history"], dict(records=256, bytes=1048576))
        large = self.run_cli("--steps", "1000000")
        self.assertEqual(large["public_history"], dict(records=2048, bytes=8388608))
        checkpoint = self.run_cli("--memory", "checkpoint", "--memory-trigger-groups", "8",
                                  "--memory-keep-groups", "2", "--steps", "64")
        self.assertEqual(checkpoint["public_history"], small["public_history"])
        self.assertEqual(checkpoint["memory"], dict(policy="checkpoint", trigger_groups=8,
                                                  keep_groups=2, lookup_after_projection=True))

    def test_plan_restrictions_and_dynamic_tools(self):
        flags = ["--allow-search", "--allow-write", "--allow-exec", "--jobs", "--agents",
                 "--parallel", "2", "--skills", "--mcp", str(self.root / "missing-mcp.json")]
        selected = self.run_cli(*flags)["tool_selection"]
        self.assertTrue(all(selected[k] for k in ("read", "search", "write", "exec", "jobs", "skills", "mcp")))
        self.assertEqual(selected["child_parallelism"], 2)
        plan = self.run_cli(*flags, "--plan")
        self.assertTrue(plan["plan"])
        self.assertTrue(all(plan["tool_selection"][k] for k in ("read", "search", "skills")))
        self.assertFalse(any(plan["tool_selection"][k] for k in ("write", "exec", "jobs", "mcp", "child_parallelism")))
        if STORE:
            value = self.run_cli("--store", str(self.root / "missing-store"), "--handoff", "9")
            self.assertTrue(value["journal_selected"] and value["handoff_selected"])

    def test_description_is_not_provider_validation(self):
        value = self.run_cli("--provider", "not-built", "--max-tokens", "123",
                             "--reasoning-effort", "not-validated")
        self.assertFalse(value["runtime_validated"])
        self.assertEqual(value["max_output_tokens"], 123)
        self.assertEqual(value["reasoning_effort"], "not-validated")

    def test_invalid_options_still_fail(self):
        for args in (("--describe",), ("--memory", "checkpoint"), ("--steps", "0"),
                     ("--memory", "keep", "--memory-keep-groups", "2"), ("--max-tokens", "10")):
            with self.subTest(args=args):
                self.run_cli(*args, expected=2)


if __name__ == "__main__":
    BINARY = Path(sys.argv.pop(1)).resolve()
    STORE = sys.argv.pop(1) == "ON"
    unittest.main()
