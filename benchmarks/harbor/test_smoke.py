"""Test the pre-trial image pull separately from the agent and verifier."""
import subprocess
import unittest
from unittest.mock import patch

import smoke


class Prepare(unittest.TestCase):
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
