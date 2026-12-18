"""Test the pre-trial image pull separately from the agent and verifier."""
import gzip
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import smoke


class Prepare(unittest.TestCase):
    def test_environment_only_exercises_the_pinned_repositories(self):
        from check_environment import CHECKS
        jobs = smoke.plan("environment")
        self.assertEqual({j["task"] for j in jobs}, set(CHECKS))
        self.assertEqual(len(jobs), 3)
        for job in jobs:
            self.assertEqual((job["repository"], job["ref"]), smoke.DEEP)
            self.assertEqual(job["suite"], "environment")

    def test_transfer_rewards_and_actual_patch_application(self):
        with gzip.open(Path(__file__).parent / "evidence/50337453953.jsonl.gz", "rt") as log:
            rows = list(map(json.loads, log))
        self.assertEqual(len(rows), 6)
        for task, (source, _) in smoke.TRANSFER.items():
            trials = [row for row in rows if row["task"].split("/")[-1] == task]
            self.assertEqual(len({r["checksum"] for r in trials}), 1)
            self.assertTrue(all(r["valid"] and not r["error"] and not r["status"] for r in trials))
            expected = [("nop", 0), ("oracle", 1)]
            if source == smoke.PRO_V2:
                expected += [("replay-nop", 0), ("replay-oracle", 1)]
                self.assertEqual([r["applied"] for r in trials[2:]], [False, True])
            self.assertEqual([(r.get("replay", r["agent"]), r["rewards"]["reward"]) for r in trials], expected)

    def test_transfer_is_separate_from_the_six_model_tasks(self):
        extra = smoke.plan("transfer")
        self.assertEqual(len(extra), 2)
        self.assertEqual({job["suite"] for job in extra}, {"controls"})
        self.assertEqual({job["folder"] for job in extra}, {"tasks", "v2/tasks"})
        self.assertEqual(len(smoke.plan("controls")), 6)
        self.assertTrue(smoke.TRANSFER.keys().isdisjoint(smoke.TASKS))
        for suite in ("paired", "controls", *smoke.AGENTS, *smoke.PAIRS):
            self.assertTrue(smoke.TRANSFER.keys().isdisjoint(j["task"] for j in smoke.plan(suite)))

    @patch("builtins.print")
    @patch("smoke.time.sleep")
    @patch("smoke.subprocess.run")
    def test_only_back_off_on_explicit_pull_throttling(self, run, sleep, _):
        limited = subprocess.CompletedProcess([], 1, stderr="Error: toomanyrequests: Rate exceeded")
        run.side_effect = [limited, subprocess.CompletedProcess([], 0)]
        smoke.pull_image("fixture")
        sleep.assert_called_once_with(15)
        self.assertEqual(run.call_args_list[0], run.call_args_list[1])

        for error, attempts in ((limited, 4), (subprocess.CompletedProcess([], 1, stderr="denied"), 1)):
            run.reset_mock()
            sleep.reset_mock()
            run.side_effect = [error] * attempts
            with self.assertRaises(subprocess.CalledProcessError):
                smoke.pull_image("fixture")
            self.assertEqual(run.call_count, attempts)
            self.assertEqual(sleep.call_count, attempts - 1)
