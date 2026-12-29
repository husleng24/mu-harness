"""Model only the guest supervisor. Never launch a tool or signal a real process."""
import contextlib
import io
import signal
import subprocess
import unittest
from unittest.mock import Mock, call, patch

import guest


class Build(unittest.TestCase):
    def setUp(self):
        popen = patch.object(guest.subprocess, "Popen")
        killpg = patch.object(guest.os, "killpg")
        self.spawn, self.kill = popen.start(), killpg.start()
        self.addCleanup(popen.stop)
        self.addCleanup(killpg.stop)
        self.process = self.spawn.return_value.__enter__.return_value
        self.process.pid = 1234
        self.events = Mock()
        self.events.attach_mock(self.process.communicate, "collect")
        self.events.attach_mock(self.kill, "signal")

    def test_nonzero_build_remains_a_failure(self):
        self.process.communicate.return_value = (b"compiler error", None)
        self.process.returncode = 2
        result = guest.run_build(["cmake", "--build", "here"], {"PATH": "fixture"})
        self.assertEqual((result.returncode, result.stdout), (2, b"compiler error"))
        self.spawn.assert_called_once_with(["/usr/bin/setpriv", "--nnp", "cmake", "--build", "here"],
                                           user=guest.BUILD, group=guest.BUILD, extra_groups=[],
                                           start_new_session=True, env={"PATH": "fixture"},
                                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(self.events.mock_calls, [call.collect(timeout=120)])

    def interrupted(self, failure):
        self.process.communicate.side_effect = [failure, (b"hidden" + b"x"*2048 + b"last line", None)]
        log = io.StringIO()
        with contextlib.redirect_stdout(log), self.assertRaises(type(failure)) as raised:
            guest.run_build(["cmake"], {})
        self.assertIs(raised.exception, failure)
        self.assertEqual(self.events.mock_calls, [
            call.collect(timeout=120), call.signal(1234, signal.SIGKILL), call.collect()])
        self.assertTrue(log.getvalue().endswith("last line\n"))
        self.assertNotIn("hidden", log.getvalue())

    def test_timeout_kills_group_before_collecting_output(self):
        self.interrupted(subprocess.TimeoutExpired(["cmake"], 120))

    def test_interrupt_when_group_just_exited_still_collects(self):
        self.kill.side_effect = ProcessLookupError()
        self.interrupted(KeyboardInterrupt())


if __name__ == "__main__":
    unittest.main()
