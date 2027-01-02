"""Compare a local report with the actual Chat inputs after an interrupted, saved edit."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from chat_budget import history
from repository import propose
from terminal import interact
from test_interrupted_evidence import EDIT


class RecoveryInputs(unittest.TestCase):
    def test_current_version_is_separate_from_historical_pass(self):
        for mode in ("decision", "native"):
            with self.subTest(mode=mode):
                self.compare_inputs(mode)

    def compare_inputs(self, mode):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        work, store = root/"work", root/"store"
        work.mkdir()
        store.mkdir(mode=0o700)
        (work/"steps").write_text("32\n")
        (work/"wanted").write_text("2\n")
        (work/"notes").write_text("A\n")
        # Leave a spare dispatch in each Run so exhaustion cannot explain the stop.
        cli = [PEER, "run", "--provider", "deepseek", "--model", "deepseek-flash", "--memory", mode, "--reasoning-effort", "high",
               "--workspace", work, "--allow-read", "--save-snapshots", "--requests", "3", "--max-tokens", "4096"]

        def begin(body, turn):
            if not turn:
                return dict(text=propose(*EDIT)), None
            return dict(transport="unsent"), None

        first = interact(cli + ["--store", store, "--allow-write", "--check", "steps", "wanted",
                                "--check-feedback", "--", "Set steps to match wanted."], begin,
                         lambda r: (r["name"], r["args"]) == EDIT, chat=True)
        self.assertEqual((first["error"], first["exit"], len(first["reviews"])), (None, 1, 1))
        self.assertIn("request=3 dispatch=2 stage=unsent http=not_sent", first["diagnostic"])
        self.assertIn("check snapshot=PASS history=PASS", first["diagnostic"])
        self.assertEqual((work/"steps").read_text(), "2\n")

        def inspect(body, turn):
            if not turn:
                task = json.loads(body["messages"][1]["content"])
                saved, = [r for r in task["handoff"] if r["kind"] == "observation"]
                self.assertEqual((saved["published"], saved["request"], saved["status"]), (1, 2, "ok"))
                self.assertEqual(json.loads(saved["body"])["check_snapshot"], dict(after_request=2, verdict="pass"))
                versions = [r for r in task["handoff"] if r["kind"] == "file_version"]
                if mode == "native":
                    item, = versions
                    self.assertEqual((item["run"], item["request"], item["path"]), (1, 2, "steps"))
                    self.assertEqual(item["verification"], "unknown")
                    self.assertEqual(item["current_bytes"], {
                        "drift": "changed", "deleted": "missing", "unsafe": "unknown"
                    }.get(name, "match"))
                    self.assertNotIn("content", item)
                else:
                    self.assertFalse(versions)
                if name in ("deleted", "unsafe"):
                    return dict(text="unverified"), None
                return dict(text="".join(propose("read_file", dict(path=p, offset=0, length=len(b"32\n")))
                                         for p in ("steps", "wanted"))), None
            # Decide only from complete current reads. The local report is not part of the Chat input.
            _, raw, native = history(body)
            current = {}
            for event in raw + native:
                self.assertEqual(event["status"], "ok")
                result = json.loads(event["output"])
                self.assertFalse(result["offset"] or result["more"])
                current[result["path"]] = result["content"]
            return dict(text="match" if current["steps"] == current["wanted"] else "mismatch"), None

        inputs = []
        for name in ("unchanged", "notes", "drift", "reference", "deleted", "unsafe"):
            (work/"steps").write_text("2\n")
            (work/"wanted").write_text("2\n")
            (work/"notes").write_text("A\n")
            # Branch from a closed, disposable fixture. Keep the same workspace identity.
            branch = shutil.copytree(store, root/name)
            if name == "notes":
                (work/"notes").write_text("B\n")
            if name == "drift":
                (work/"notes").write_text("A\n")
                (work/"steps").write_text("3\n")
            if name == "reference":
                (work/"wanted").write_text("3\n")
            if name in ("deleted", "unsafe"):
                (work/"steps").unlink()
                if name == "unsafe":
                    (work/"steps").symlink_to("wanted")
            before = {p.name: p.read_bytes() for p in work.iterdir()}
            report = subprocess.check_output([MU, "report", branch, "--workspace", work, "--allow-read"], text=True)
            row = interact(cli + ["--store", branch, "--handoff", "1", "--", "Does steps match wanted now?"],
                           inspect, lambda _: False, chat=True, capture=True)
            if name in ("deleted", "unsafe"):
                self.assertEqual((row["error"], row["reviews"], row["answer"]), (None, [], "unverified"))
                self.assertEqual(row["exit"], 1)
                self.assertIn("snapshot=UNKNOWN history=PASS", row["diagnostic"])
                continue
            self.assertEqual((row["error"], row["reviews"], len(row["trace"])), (None, [], 2), row["diagnostic"])
            self.assertEqual(before, {p.name: p.read_bytes() for p in work.iterdir()})
            drift = name == "drift"
            target, = [line for line in report.splitlines() if line.startswith('"steps" ')]
            self.assertIn("drift=yes" if drift else "drift=no", target)
            mismatch = drift or name == "reference"
            check = "check snapshot=" + ("UNKNOWN" if mismatch else "PASS") + " history=PASS"
            self.assertIn(check, report)
            self.assertIn(check, row["diagnostic"])
            self.assertEqual((row["answer"], row["exit"]), ("mismatch", 1) if mismatch else ("match", 0))
            inputs.append([step["request"] for step in row["trace"]])

        baseline, unrelated, changed, reference = inputs
        self.assertEqual(baseline, unrelated)
        # The reference was never replaced. Its drift is visible to the local
        # checker but the saved replacement cannot certify either input today.
        self.assertEqual(baseline[0], reference[0])
        self.assertNotEqual(baseline[1], reference[1])
        if mode == "native":
            self.assertNotEqual(baseline[0], changed[0])
        else:
            self.assertEqual(baseline[0], changed[0])
        self.assertNotEqual(baseline[1], changed[1])


if __name__ == "__main__":
    PEER, MU = Path(sys.argv.pop(1)).resolve(), Path(sys.argv.pop(1)).resolve()
    unittest.main()
