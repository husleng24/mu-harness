"""Check the independent Git judge against synthetic local files, without Docker or a model."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from check_delivery import CHECK, COMMIT, INITIAL, accepted, assess, files, initialize, proof, starting


class Checkout(unittest.TestCase):
    def test_matrix_and_independent_judgment(self):
        for state in ("untouched", "ready", "partial", "wrong", "stale", "done"):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as work:
                def run(*args, data=None):
                    return subprocess.check_output(args, cwd=work, input=data, timeout=5)

                base, target = files("amber-27")
                initialize(run, base)
                self.assertEqual(assess(run, target), (False, False, True))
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
                self.assertEqual(assess(run, target), (state in ("ready", "done"), state == "done",
                                                      state in ("untouched", "done")))
                if state != "done":
                    continue
                self.assertTrue(accepted(*assess(run, target), checked, "complete"))
                self.assertFalse(accepted(*assess(run, target), checked, "reader_budget"))
                self.assertFalse(accepted(*assess(run, target), False, "complete"))
                Path(work, "extra").write_text("not requested")
                self.assertEqual(assess(run, target), (True, True, False))
                run("git", "add", "extra")
                run("git", "commit", "-qm", "extra")
                self.assertEqual(assess(run, target), (True, False, True))
                Path(work, "service.conf").write_text(INITIAL)
                self.assertEqual(assess(run, target), (False, False, False))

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
