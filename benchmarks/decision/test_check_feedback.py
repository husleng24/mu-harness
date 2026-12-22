"""Use only the selected public verdict to decide whether to try a different edit."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from repository import propose
from terminal import interact
from workspace import evidence


def write(text, path="result"):
    return propose("write_file", dict(path=path, content=text, overwrite=True))


def edit(old, new):
    return propose("apply_edits", dict(path="result", edits=[dict(old_text=old, new_text=new)]))


def read():
    return propose("read_file", dict(path="notes", offset=0, length=4096))


class CheckFeedback(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.reference = self.root/"fixture.ref"
        self.reference.write_text("green")
        (self.root/"notes").write_text("unrelated")

    def run_cli(self, respond, feedback=True, budget=10, deny=False, extra=()):
        command = [str(PEER), "run", "--model", "local", "--workspace", str(self.root),
                   "--allow-read", "--allow-write", "--requests", str(budget), "--steps", "20"]
        if feedback:
            command.append("--check-feedback")
        command.extend(["--check", "result", "fixture.ref", *extra, "--", "Prepare the result."])

        def approve(review):
            return (not deny and review["name"] in ("write_file", "apply_edits")
                    and review["args"].get("path") in ("result", "notes"))

        return interact(command, respond, approve, capture=True)

    def sequence(self, *steps, **options):
        return self.run_cli(lambda body, turn: (dict(text=steps[turn]), None), **options)

    def test_failure_guides_edit(self):
        def respond(body, turn):
            self.assertNotIn("fixture.ref", json.dumps(body))
            if not turn:
                return dict(text=write("red")), None
            _, _, raw = evidence(body)
            self.assertEqual(raw[-1]["status"], "ok")
            snapshot = json.loads(raw[-1]["output"])["check_snapshot"]
            self.assertEqual(snapshot["after_request"], turn*2)
            if snapshot["verdict"] == "fail" and turn == 1:
                self.assertNotIn("green", json.dumps(body))
                return dict(text=edit("red", "green")), None
            self.assertEqual(snapshot["verdict"], "pass")
            return dict(text="verified"), None

        result = self.run_cli(respond)
        self.assertEqual(result["exit"], 0, result["diagnostic"])
        self.assertEqual(result["answer"], "verified")
        self.assertEqual(len(result["trace"]), 3)
        self.assertEqual((self.root/"result").read_text(), "green")
        self.assertIn("snapshot=PASS", result["diagnostic"])

    def test_failed_comparison_does_not_undo_the_edit(self):
        target = self.root/"result"
        target.write_text("unset")
        result = self.sequence(edit("unset", "red"), edit("unset", "green"), "done")
        self.assertEqual(len(result["reviews"]), 2)
        self.assertEqual(result["exit"], 1, result["diagnostic"])
        self.assertEqual(target.read_text(), "red")
        self.assertIn("snapshot=FAIL", result["diagnostic"])
        first, stale = [evidence(step["request"])[2][-1] for step in result["trace"][1:]]
        change = json.loads(first["output"])
        self.assertEqual(first["status"], "ok")
        self.assertIs(change["applied"], True)
        self.assertEqual(change["change"]["after_preview"], "red")
        self.assertEqual(change["check_snapshot"], {"after_request": 2, "verdict": "fail"})
        failure = json.loads(stale["output"])
        self.assertEqual(stale["status"], "error")
        self.assertEqual(failure["error"], "no_match")
        self.assertIs(failure["applied"], False)
        self.assertNotIn("check_snapshot", failure)

    def test_scope_and_terminal_check(self):
        for feedback, denied, path in ((False, False, "result"), (True, True, "result"), (True, False, "notes")):
            with self.subTest(feedback=feedback, denied=denied, path=path):
                result = self.sequence(write("red", path), "done", feedback=feedback, deny=denied)
                self.assertEqual(result["exit"], 1, result["diagnostic"])
                self.assertEqual(len(result["trace"]), 2)
                self.assertNotIn("check_snapshot", json.dumps(result["trace"]))
                self.assertNotIn("fixture.ref", json.dumps(result["trace"]))
                if denied:
                    self.assertEqual(evidence(result["trace"][1]["request"])[2][-1]["status"], "denied")

    def test_earlier_pass_cannot_finish_later_version(self):
        result = self.sequence(write("green"), edit("green", "red"), read(), read(), "done")
        self.assertEqual(result["exit"], 1, result["diagnostic"])
        self.assertIn("snapshot=FAIL", result["diagnostic"])
        _, view, _ = evidence(result["trace"][-1]["request"])
        self.assertIn("check_after_request=2 verdict=pass", view["events"][0]["detail"])
        self.assertIn("check_after_request=4 verdict=fail", view["events"][1]["detail"])

    def test_reference_drift_and_final_recheck(self):
        def respond(body, turn):
            if turn == 0:
                self.reference.write_text("changed")
                return dict(text=write("changed")), None
            _, _, raw = evidence(body)
            self.assertEqual(json.loads(raw[-1]["output"])["check_snapshot"]["verdict"], "unknown")
            return dict(text="done"), None
        result = self.run_cli(respond)
        self.assertEqual(result["exit"], 1, result["diagnostic"])
        self.assertIn("snapshot=UNKNOWN", result["diagnostic"])

        def drift(body, turn):
            if turn == 0:
                return dict(text=write("changed")), None
            self.assertIn("pass", json.dumps(body))
            (self.root/"result").unlink()
            return dict(text="done"), None
        result = self.run_cli(drift)
        self.assertEqual(result["exit"], 1, result["diagnostic"])
        self.assertIn("snapshot=UNKNOWN", result["diagnostic"])

    def test_budget_and_options(self):
        result = self.sequence(write("green"), budget=1)
        self.assertEqual(result["exit"], 1, result["diagnostic"])
        self.assertIn("memory_error=budget", result["diagnostic"])
        self.assertEqual(len(result["trace"]), 1)
        for extra in (["--check-feedback"], ["--plan"]):
            result = self.sequence(extra=extra)
            self.assertEqual((result["exit"], result["trace"]), (2, []))
        for opts in (["--allow-write"], ["--check", "result", "fixture.ref"]):
            command = [str(PEER), "run", "--model", "local", "--workspace", str(self.root),
                       "--allow-read", "--requests", "2", "--check-feedback", *opts, "--", "Task"]
            result = interact(command, None, None)
            self.assertEqual((result["exit"], result["trace"]), (2, []))


if __name__ == "__main__":
    PEER = Path(sys.argv.pop(1))
    unittest.main()
