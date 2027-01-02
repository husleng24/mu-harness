"""Compare a check with a skip at the real CLI terminal, without a model service."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from chat_budget import history
from repository import propose
from terminal import interact


EDIT = "apply_edits", dict(path="steps", edits=[dict(old_text="32", new_text="2")])
CHECK = "bash", dict(cwd=".", command="sh check.sh")
SCRIPT = ('test -f enabled || { echo SKIP; exit 0; }\n'
          'test "$(cat steps)" = 2 && echo PASS\n')


class InterruptedEvidence(unittest.TestCase):
    def session(self, enabled, options, stored=False, check_first=False, reference=None):
        with tempfile.TemporaryDirectory() as tmp:
            work, store = Path(tmp).resolve()/"project", Path(tmp).resolve()/"store"
            work.mkdir()
            (work/"steps").write_text("32\n")
            (work/"check.sh").write_text(SCRIPT)
            if enabled:
                (work/"enabled").touch()
            if reference is not None:
                (work/"wanted").write_text(reference)
                options = [*options, "--check", "steps", "wanted"]
            expected = "PASS\n" if enabled else "SKIP\n"
            actions = (CHECK, EDIT) if check_first else (EDIT, CHECK)

            def approve(review):
                self.assertEqual((review["name"], review["args"]), actions[review["turn"] - 1])
                return True

            def respond(body, turn):
                if not turn:
                    return dict(text=propose(*actions[0])), None
                _, raw, native = history(body)
                observed = (raw + native)[-1]
                if check_first and turn == 1:
                    self.assertEqual(observed["status"], "error")
                    self.assertEqual(json.loads(observed["output"])["exit_code"], 1)
                else:
                    self.assertEqual(observed["status"], "ok")
                    result = json.loads(observed["output"])
                    if actions[turn - 1] == EDIT:
                        self.assertTrue(result["applied"])
                    else:
                        self.assertEqual((result["exit_code"], result["stdout"]), (0, expected))
                if turn == 1:
                    return dict(text=propose(*actions[1])), None
                return dict(transport="unsent"), None

            command = [PEER, "run", "--provider", "deepseek", "--model", "local", "--reasoning-effort", "high",
                       "--workspace", work, "--allow-read", "--allow-write", "--allow-exec",
                       "--requests", "4", "--max-tokens", "4096", *options]
            if stored:
                store.mkdir(mode=0o700)
                command.extend(["--store", store])
            goal = "Check steps and fix the failure." if check_first else "Set steps to 2 and run the check."
            row = interact(command + ["--", goal], respond, approve, chat=True)
            log = row["diagnostic"]
            self.assertEqual((row["error"], row["exit"], len(row["reviews"])), (None, 1, 2), log)
            self.assertIn("Task not verified as completed", log)
            if stored and check_first:
                self.assertIn("unresolved_effect run=1 request=2 state=published_error blocked_request=4", log)
                self.assertEqual(len(row["trace"]), 2)
                self.assertNotIn("model_interruption", log)
                self.assertIn("Journal finalization incomplete", log)
                self.assertEqual((work/"steps").read_text(), "32\n")
                return
            self.assertEqual(len(row["trace"]), 3, log)
            self.assertIn("model_interruption", log)
            self.assertIn("http=not_sent", log)
            self.assertEqual((work/"steps").read_text(), "2\n")
            if options:
                self.assertIn("tests=unclassified independent_verification=unknown", log)
                self.assertIn("snapshot=UNKNOWN", log)
                self.assertIn("\n-32\n+2\n", log)
                # The observation time is unrelated to the script branch. Keep all other bytes.
                log, changes = re.subn(r" observed_unix_s=\d+ ", " observed_unix_s=T ", log)
                self.assertEqual(changes, 1)
            if stored:
                data = subprocess.check_output([MU, "memory", "export", store])
                rows = [json.loads(line) for line in data.splitlines()]
                record, = [r for r in rows if r["kind"] == "observation" and r["request"] == 4]
                self.assertEqual((record["published"], record["status"]), (1, "ok"))
                self.assertEqual(json.loads(record["body"])["stdout"], expected)
            return row["answer"], log

    def test_terminal_and_saved_observation(self):
        tracked = ["--activity", "--track", "steps", "--diff"]
        for options, saved in [([], False), (tracked, False), (tracked, True)]:
            with self.subTest(options=options, saved=saved):
                passed = self.session(True, options, saved)
                skipped = self.session(False, options, saved)
                self.assertEqual(passed, skipped)

    def test_failed_check_before_edit(self):
        for stored in (False, True):
            with self.subTest(stored=stored):
                self.session(True, [], stored, check_first=True)

    def test_matching_the_reference_and_running_the_script_check_are_independent(self):
        for reference, verdict in [("2\n", "PASS"), ("3\n", "FAIL")]:
            with self.subTest(verdict=verdict):
                options = ["--activity", "--diff"]
                passed = self.session(True, options, reference=reference)
                skipped = self.session(False, options, reference=reference)
                self.assertEqual(passed, skipped)
                self.assertIn("check snapshot=" + verdict, passed[1])


if __name__ == "__main__":
    PEER, MU = Path(sys.argv.pop(1)).resolve(), Path(sys.argv.pop(1)).resolve()
    unittest.main()
