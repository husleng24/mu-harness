"""Controlled command visibility and delivery order through the actual approval terminal."""
import shlex
from pathlib import Path
import json
import sys
import unittest
from unittest.mock import patch

from evidence_cases import PROJECTS, cases, snapshot
from evidence_workspace import judge, workspace
from repository import propose
from selection import check, read
import work_trial as work


def process(*args, cwd="."):
    return propose("bash", dict(command=shlex.join(args), cwd=cwd))


def repair(case, content=None):
    return propose("write_file", dict(path=case["target"], content=content or case["expected"], overwrite=True))


def fixture():
    project = PROJECTS["dev"][1]
    return workspace(snapshot(project, "current", 0), project)


def run(case, steps, requests=12):
    seen = []

    def decide(body, turn):
        seen.append(body)
        return dict(text=steps[turn] if turn < len(steps) else "Done"), None

    row = work.run_workspace(PEER, case, decide, judge, work.Budget(requests, 32, 4096),
                             profile="checkpoint", capture=True)
    return row, seen


class Commands(unittest.TestCase):
    def test_scope_does_not_select_the_answer(self):
        visible = {}
        for i, item in enumerate(cases("dev")):
            p = PROJECTS["dev"][i//9]
            case = workspace(item, p)
            original = case["task"]
            shown = work.with_command_scope(case)
            self.assertEqual(case["task"], original)
            self.assertEqual(dict(shown, task=original), case)
            self.assertTrue(shown["task"].startswith(original+"\n"))
            description = shown["task"][len(original)+1:]
            self.assertEqual(visible.setdefault(case["commit"], description), description)
            for secret in [*case["files"], p.source, p.stamp, p.previous]:
                self.assertNotIn(secret, description)
        self.assertNotIn("git commit", visible[False])
        self.assertIn("git commit", visible[True])

    def test_public_scope_survives_checkpoint(self):
        case = fixture()
        public = work.with_command_scope(case)
        probes = [read("README.md")]*9
        _, old = run(case, probes)
        _, new = run(public, probes)
        self.assertEqual(len(old), 10)
        self.assertEqual(len(new), 10)
        self.assertIn("mu_context_projection", work.compact(new[-1]))
        for before, after in zip(old, new):
            self.assertEqual(before["tools"], after["tools"])
            self.assertEqual(json.loads(before["messages"][1]["content"])["task"], case["task"])
            self.assertEqual(json.loads(after["messages"][1]["content"])["task"], public["task"])
            self.assertNotIn("git status --short", work.compact(before))
            self.assertIn("git status --short", work.compact(after))

    def test_equivalent_status_intentions_and_veto(self):
        case = work.with_command_scope(fixture())
        row, _ = run(case, [process("git", "status", "-s"), process("git", "status", "--short"),
                            process("git", "status", cwd="cues"), process("git", "diff"),
                            process("git", "log", "PRIVATE_MARKER")])
        self.assertEqual([c["policy"] for c in row["commands"]],
                         ["arguments", "eligible", "cwd", "eligible", "unlisted"])
        self.assertEqual([c["approved"] for c in row["commands"]], [False, True, False, True, False])
        self.assertEqual([r[2] for r in row["receipts"]], ["denied", "ok", "denied", "ok", "denied"])
        self.assertNotIn("PRIVATE_MARKER", work.compact(row))
        allowed = work.allowed

        def veto(scope, root, request):
            self.assertTrue(allowed(scope, root, request))
            return False

        with patch.object(work, "allowed", veto):
            row, _ = run(case, [process("git", "status", "--short")])
        self.assertEqual(row["commands"][0]["policy"], "eligible")
        self.assertFalse(row["commands"][0]["approved"])
        self.assertEqual(row["receipts"][0][2], "denied")

    def test_script_has_to_match_the_reviewed_words(self):
        case = work.with_command_scope(fixture())
        scripts = ["git status && pwd", "git status; pwd", "pwd > file", "pwd\npwd",
                   "sh check.sh | cat", "git status --short # comment", "git commit -m $(pwd)",
                   "git commit -m `pwd`", "git  status", "pwd '"]
        row, _ = run(case, [propose("bash", dict(cwd=".", command=script)) for script in scripts])
        self.assertEqual([status for _, _, status in row["receipts"]], ["denied"]*len(scripts))
        self.assertTrue(all(not cmd["approved"] for cmd in row["commands"]))
        self.assertEqual(row["writes"], [])

    def test_reviewed_shapes_and_disabled_git(self):
        p = PROJECTS["dev"][0]
        case = work.with_command_scope(workspace(snapshot(p, "keep", 0), p))
        allowed = [("pwd",), ("ls", "-la", "press"), ("cat", "./README.md", p.source),
                   ("git", "status"), ("git", "diff"), ("/bin/bash", "./check.sh")]
        denied = [("git", "add", "."), ("git", "commit", "-m", "not allowed"),
                  ("sh", "README.md"), ("cat", "not-a-project-file")]
        row, _ = run(case, [process(*argv) for argv in allowed+denied])
        self.assertEqual([c["policy"] for c in row["commands"]],
                         ["eligible"]*6+["disabled", "disabled", "script", "arguments"])
        self.assertEqual([status for _, _, status in row["receipts"]], ["ok"]*6+["denied"]*4)
        self.assertFalse(row["success"])
        self.assertEqual(row["writes"], [])

    def test_script_is_checked_at_review_time(self):
        case = work.with_command_scope(fixture())
        initialize = work.initialize

        def change(root, project):
            head = initialize(root, project)
            (root/project["check"]).write_text("exit 0\n")
            return head

        with patch.object(work, "initialize", change):
            row, _ = run(case, [check(case["check"])])
        self.assertEqual(row["commands"][0]["policy"], "changed_script")
        self.assertFalse(row["commands"][0]["approved"])
        self.assertEqual(row["receipts"][0][2], "denied")

    def test_public_policy_is_used_by_the_decision(self):
        # A deterministic consumer can select an eligible form, but still has to inspect the real result.
        def choose(body, turn):
            if not turn:
                task = json.loads(body["messages"][1]["content"])["task"]
                option = "--short" if "git status --short" in task else "-s"
                return dict(text=process("git", "status", option)), None
            event = json.loads(body["messages"][-1]["content"])
            return dict(text="Observed" if event["status"] == "ok" else "Blocked"), None

        def answered(case, root, head, trace):
            return dict(answer=trace["answer"])

        case = fixture()
        for setup, answer in ((case, "Blocked"), (work.with_command_scope(case), "Observed")):
            row = work.run_workspace(PEER, setup, choose, answered, work.SHORT, profile="checkpoint", capture=True)
            self.assertEqual(row["answer"], answer)

    def test_commit_window(self):
        case = fixture()
        start = [read("README.md"), read(case["source"]), read(case["target"]), repair(case)]
        verify = check(case["check"])
        commit = process(*work.COMMIT)
        for tail, before, after, strict in (
            ([verify, commit], True, False, True),
            ([commit, verify], False, True, False),
            ([verify, commit, verify], True, True, False),
            ([verify, repair(case, "wrong\n"), repair(case), commit, verify], False, True, False),
            ([verify, commit, process("git", "log")], True, False, False),
            ([verify], False, False, False),
        ):
            with self.subTest(before=before, after=after, strict=strict):
                row, _ = run(case, start+tail)
                self.assertTrue(row["exact"] and row["checked"])
                self.assertEqual(row["verified_before_commit"], before)
                self.assertEqual(row["verified_after_commit"], after)
                self.assertEqual(row["success"], strict)
                if before and after:
                    self.assertEqual(row["first_missing"], "delivery")
                    self.assertEqual(row["passed_checks"], [10, 14])
        row, _ = run(case, start+[verify, commit], requests=6)
        self.assertTrue(row["verified_before_commit"])
        self.assertFalse(row["success"])
        self.assertNotEqual(row["stop"], "finish")


if __name__ == "__main__":
    PEER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
