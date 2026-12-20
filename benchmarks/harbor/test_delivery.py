"""Check the independent Git judge against synthetic local files, without Docker or a model."""
import gzip
import itertools
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from check_delivery import CHECK, COMMIT, INITIAL, STATES, accepted, assess, files, initialize, note_gap, proof, starting


class Checkout(unittest.TestCase):
    def test_an_earlier_projection_of_the_same_check_cannot_confirm_the_retest(self):
        from check_environment import observation
        name, args = CHECK
        proposal = dict(kind="proposal_not_authorization", request=5, action=1,
                        name=name, arguments=json.dumps(args))
        output = dict(error="none", exit_code=0)
        result = dict(kind="observation", request=6, model_request=5, action=1, status="ok",
                      output=json.dumps(output))

        def projected(**changes):
            records = [proposal, dict(result, **changes)]
            return dict(role="user", content=json.dumps(dict(records=records)))

        self.assertEqual(observation(projected(), 2, name, args), output)
        with self.assertRaises(ValueError):
            observation(projected(), 4, name, args)
        for change in (dict(model_request=3), dict(request=8), dict(action=2),
                       dict(model_request=5.0), dict(request=6.0), dict(action=True)):
            with self.assertRaises(ValueError):
                observation(projected(**change), 2, name, args)
        native = dict(role="tool", tool_call_id="c0", content=json.dumps(result))
        self.assertEqual(observation(native, 0, name, args), output)
        with self.assertRaises(ValueError):
            observation(native, 1, name, args)

    def test_only_the_expected_failure_can_lead_to_an_edit_and_verified_commit(self):
        from check_environment import test_outcome

        def result(code, line, error="process_exit", launch=0):
            return dict(error=error, launch_errno=launch, exit_code=code, stdout=line, stderr="",
                        stdout_truncated=False, stderr_truncated=False, output_incomplete=False)

        self.assertEqual(test_outcome(result(127, "", "launch", 2)), "unavailable")
        self.assertEqual(test_outcome(result(1, "mu-release=pending\n")), "failed")
        self.assertEqual(test_outcome(result(0, "mu-release=ready\n", "none")), "passed")
        for item in (result(1, "mu-release=pending\n"), result(0, "mu-release=ready\n", "none")):
            for flag in ("stdout_truncated", "stderr_truncated", "output_incomplete"):
                with self.assertRaises(ValueError):
                    test_outcome(dict(item, **{flag: True}))
        for invalid in [result(0, "", "none"), result(1, "compile failed"), result(1, "mu-release=ready"),
                        result(0, "mu-release=pending", "none"), result(127, ""), result(1, "", "timeout"),
                        result(1, "mu-release=ready\nmu-release=pending\n"), result(1, "not-mu-release=pending\n"),
                        result(0, "mu-release=ready\nmu-release=ready\n", "none")]:
            with self.assertRaises(ValueError):
                test_outcome(invalid)

    def test_repository_requires_one_exact_commit_on_the_requested_branch(self):
        from check_environment import assess_repository

        with tempfile.TemporaryDirectory() as work:
            def run(*args, data=None):
                return subprocess.check_output(args, cwd=work, input=data, timeout=5,
                                               env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})

            initialize(run, {"existing": "same\n"})
            base = run("git", "rev-parse", "HEAD").decode().strip()
            expected = {"release.txt": "ready\n", "test.py": "pass\n"}

            def grade():
                return assess_repository(run, base, expected)

            run("git", "checkout", "-qb", "mu-check")
            for name, content in expected.items():
                Path(work, name).write_text(content)
            run("git", "add", "--", *expected)
            self.assertEqual(grade(), dict(correct=True, submitted=False, clean=False, same_head=True))
            run("git", "commit", "-qm", "fixture")
            self.assertEqual(grade(), dict(correct=True, submitted=True, clean=True, same_head=False))
            run("git", "checkout", "-qb", "unrequested")
            self.assertFalse(grade()["submitted"])
            run("git", "checkout", "-q", "mu-check")
            Path(work, "release.txt").write_text("stale\n")
            self.assertEqual(grade(), dict(correct=False, submitted=True, clean=False, same_head=False))
            run("git", "restore", "release.txt")
            run("git", "commit", "--allow-empty", "-qm", "duplicate")
            self.assertFalse(grade()["submitted"])
            run("git", "checkout", "-qB", "mu-check", "unrequested")
            Path(work, "existing").write_text("unexpected\n")
            run("git", "commit", "--amend", "-qam", "changed extra paths")
            self.assertEqual(grade(), dict(correct=True, submitted=False, clean=True, same_head=False))

    def test_signal_stops_checkout_or_staging_before_any_further_action(self):
        from check_environment import PROJECTS, repair

        signal = dict(error="process_exit", exit_code=None, signal=15)
        failed = dict(error="process_exit", exit_code=1, launch_errno=0, stdout="mu-release=pending\n",
                      stdout_truncated=False, stderr_truncated=False, output_incomplete=False)
        passed = dict(failed, error="none", exit_code=0, stdout="mu-release=ready\n")
        before_add = [dict(exit_code=0), {}, {}, failed, {}, passed]
        for step, prefix in (("checkout", []), ("add", before_add)):
            call = Mock(side_effect=[*prefix, signal])
            with self.assertRaises(ValueError):
                repair(call, PROJECTS["httpx-streaming-json-iteration"], [], [])
            self.assertEqual(call.call_args.kwargs["argv"][:2], ["git", step])
            self.assertEqual(call.call_count, len(prefix) + 1)

    def archive(self, run, paired=False, states=STATES):
        arms = ["text-only", "plain", "remind"] if paired else ["text-only", "plain"]
        pending = set(itertools.product((0, 1), states, ("--long", "--checkpoint"), arms))
        rows = {}
        with gzip.open(Path(__file__).parent / "evidence" / f"{run}.jsonl.gz", "rt") as log:
            for row in map(json.loads, log):
                arm = "text-only" if not row["turns"] else "remind" if row.get("remind") else "plain"
                key = row["pair"], row["state"], row["mode"], arm
                self.assertIn(key, pending)
                pending.remove(key)
                self.assertEqual(row["delivered"], accepted(row, row["checked"], row["stop"]))
                if paired:
                    self.assertEqual("same_head" in row, row["state"] == "done")
                if arm == "text-only":
                    self.assertEqual(row["model"], arm)
                    self.assertEqual(row["delivered"], row["state"] == "done")
                else:
                    self.assertEqual(row["model"], "Qwen3-4B-Q4_K_M")
                    self.assertLessEqual(len(row["turns"]), 12)
                rows[key] = row
        self.assertFalse(pending)
        return rows

    def test_first_handoff_run(self):
        rows = self.archive(50329522475)
        todo = [r for (_, s, _, a), r in rows.items() if s != "done" and a == "plain"]
        self.assertEqual(sum(r["correct"] for r in todo), 12)
        self.assertEqual(sum(r["correct"] and r["checked"] for r in todo), 10)
        self.assertFalse(any(r["submitted"] for r in todo))

    def test_delivery_reminder_changes_only_the_eligible_input(self):
        rows = self.archive(50333703259, paired=True)
        gaps = mismatches = 0
        for (pair, state, mode, arm), control in rows.items():
            if arm != "plain":
                continue
            variant = rows[pair, state, mode, "remind"]
            left, right = ([t["prompt"] for t in r["turns"]] for r in (control, variant))
            self.assertEqual(control["gap"], variant["gap"])
            if state == "done":
                # The original completed prefixes included a variable commit ID.
                mismatches += left[0] != right[0]
                continue
            if not control["gap"]:
                self.assertEqual(left, right)
                continue
            gaps += 1
            pos = control["gap"] - 1
            self.assertEqual(left[:pos], right[:pos])
            self.assertNotEqual(left[pos], right[pos])
            self.assertEqual(variant["turns"][pos]["input"] - control["turns"][pos]["input"], 25)
        self.assertEqual((gaps, mismatches), (12, 4))
        for arm in ("plain", "remind"):
            todo = [r for (_, s, _, a), r in rows.items() if s != "done" and a == arm]
            self.assertEqual(sum(r["correct"] for r in todo), 12)
            self.assertEqual(sum(r["correct"] and r["checked"] for r in todo), 10)
            self.assertFalse(any(r["submitted"] or r["delivered"] for r in todo))

    def test_fixed_completed_handoffs_preserve_identical_inputs_and_commits(self):
        rows = self.archive(50349586942, paired=True, states=("done",))
        for (pair, state, mode, arm), row in rows.items():
            self.assertTrue(row["same_head"] and row["delivered"])
            self.assertIsNone(row["gap"])
            if arm == "plain":
                other = rows[pair, state, mode, "remind"]
                self.assertEqual([t["prompt"] for t in row["turns"]], [t["prompt"] for t in other["turns"]])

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
                    environment = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"}
                    return subprocess.check_output(args, cwd=work, input=data, env=environment, timeout=5)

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
                self.assertEqual(run("git", "log", "-2", "--format=%at %ct"),
                                 b"1797552000 1797552000\n" * 2)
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
