"""Check the independent Git judge against synthetic local files, without Docker or a model."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from check_delivery import CHECK, COMMIT, INITIAL, accepted, assess, files, initialize, note_gap, proof, starting


class Checkout(unittest.TestCase):
    def test_gap_is_a_local_policy_fact_only(self):
        packet = [dict(role="system", content="policy"), dict(role="user", content="task"),
                  dict(role="tool", content="observation")]
        note_gap(packet)
        self.assertEqual(packet[1:], [dict(role="user", content="task"), dict(role="tool", content="observation")])
        self.assertTrue(packet[0]["content"].startswith("policy\n"))
        self.assertIn("Git HEAD", packet[0]["content"])
        with self.assertRaises(ValueError):
            note_gap(packet[1:])

    def test_matrix_and_independent_judgment(self):
        for state in ("untouched", "ready", "partial", "wrong", "stale", "done"):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as work:
                def run(*args, data=None):
                    return subprocess.check_output(args, cwd=work, input=data, timeout=5)

                base, target = files("amber-27")
                initialize(run, base)
                self.assertEqual(assess(run, target), dict(correct=False, submitted=False, clean=True))
                seed, pending = starting(state, base, target)
                checked = False
                for name, args in seed:
                    if name == "write_file":
                        Path(work, args["path"]).write_bytes(args["content"].encode())
                    if name == "run_process":
                        run(*args["argv"])
                    checked = proof(checked, (name, args), "ok")
                self.assertEqual(checked, state == "done")
                self.assertEqual({f: Path(work, f).read_text() for f in base}, pending)
                self.assertEqual(assess(run, target), dict(correct=state in ("ready", "done"),
                                                         submitted=state == "done",
                                                         clean=state in ("untouched", "done")))
                if state != "done":
                    continue
                initial = run("git", "rev-parse", "HEAD")
                good = assess(run, target, initial)
                self.assertTrue(accepted(good, checked, "complete"))
                self.assertFalse(accepted(good, checked, "reader_budget"))
                self.assertFalse(accepted(good, False, "complete"))
                run("git", "commit", "--allow-empty", "-qm", "duplicate")
                repeat = assess(run, target, initial)
                self.assertTrue(repeat["submitted"])
                self.assertFalse(repeat["same_head"])
                self.assertFalse(accepted(repeat, checked, "complete"))
                run("git", "config", "status.showUntrackedFiles", "no")
                Path(work, "extra").write_text("not requested")
                self.assertEqual(assess(run, target), dict(correct=True, submitted=True, clean=False))
                run("git", "add", "extra")
                run("git", "commit", "-qm", "extra")
                self.assertEqual(assess(run, target), dict(correct=True, submitted=False, clean=True))
                Path(work, "service.conf").write_text(INITIAL)
                self.assertEqual(assess(run, target), dict(correct=False, submitted=False, clean=False))

    def test_stale_check_and_failed_lookups_cannot_confirm_a_change(self):
        self.assertTrue(proof(False, CHECK, "ok"))
        self.assertTrue(proof(True, COMMIT, "ok"))
        self.assertFalse(proof(True, CHECK, "error"))
        self.assertFalse(proof(False, ("read_evidence", {}), "ok"))
        self.assertFalse(proof(True, ("write_file", {}), "error"))
        self.assertFalse(proof(True, ("edit_file", {}), "ok"))
        self.assertFalse(proof(True, ("run_process", dict(cwd=".", argv=["sh", "-c", "exit 0"])), "ok"))


if __name__ == "__main__":
    unittest.main()
