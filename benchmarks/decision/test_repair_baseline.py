"""Check delivery and known stop points, not simulated model intelligence."""
from pathlib import Path
import sys
import unittest

from repair_baseline import trial


class RepairBaseline(unittest.TestCase):
    def run_case(self, **options):
        value = trial(PEER, chat=CHAT, **options)
        self.assertEqual(value["kind"], "deterministic_control")
        self.assertTrue(value["scope_preserved"])
        return value

    def test_feedback_and_context_profiles(self):
        for increment in (3, 7):
            results = {}
            for memory in ("keep", "decision", "checkpoint"):
                with self.subTest(increment=increment, memory=memory):
                    value = self.run_case(increment=increment, memory=memory)
                    self.assertTrue(value["delivered"], value)
                    self.assertEqual(value["checks"], [1, 0])
                    self.assertEqual((value["requests"], value["approvals"], value["denials"]), (6, 3, 0))
                    self.assertEqual(value["memory_error"], "none")
                    self.assertTrue(value["changed"] and value["oracle_pass"])
                    results[memory] = value
            self.assertEqual(results["keep"]["native_results"], [0, 1, 2, 3, 4, 5])
            self.assertEqual(results["checkpoint"]["native_results"], results["keep"]["native_results"])
            self.assertEqual(results["keep"]["generation"], 0)
            self.assertEqual(results["checkpoint"]["generation"], 0)
            self.assertEqual(results["decision"]["generation"], 3)
            self.assertEqual(results["decision"]["projected_requests"], 3)
            self.assertEqual(results["decision"]["native_results"], [0, 1, 2, 0, 0, 0])

    def test_describe_does_not_change_requests_or_delivery(self):
        inspected = self.run_case()
        plain = self.run_case(describe_config=False)
        self.assertIsNotNone(inspected.pop("profile"))
        self.assertIsNone(plain.pop("profile"))
        self.assertEqual(inspected, plain)

    def test_request_budget_keeps_unverified_changes(self):
        value = self.run_case(requests=4)
        self.assertFalse(value["delivered"])
        self.assertTrue(value["changed"] and value["oracle_pass"])
        self.assertEqual(value["checks"], [1])
        self.assertEqual(value["requests"], 4)
        self.assertEqual(value["memory_error"], "budget")
        self.assertEqual(value["host"]["has_finish"], 0)
        self.assertEqual(value["exit"], 1)

    def test_steps_are_not_model_requests(self):
        value = self.run_case(steps=8)
        self.assertFalse(value["delivered"])
        self.assertTrue(value["changed"] and value["oracle_pass"])
        self.assertEqual(value["checks"], [1])
        self.assertEqual(value["requests"], 4)
        self.assertEqual(value["memory_error"], "none")
        self.assertEqual(value["host"]["has_finish"], 1)
        self.assertEqual(value["host"]["finish"], 4)  # MU_BUDGET_EXHAUSTED in the CLI diagnostic.
        self.assertEqual(value["exit"], 1)

    def test_denial_never_becomes_a_change(self):
        value = self.run_case(deny=True)
        self.assertEqual(value["denials"], 1)
        self.assertFalse(value["changed"] or value["oracle_pass"] or value["delivered"])
        self.assertEqual(value["checks"], [1])
        self.assertEqual(value["answer"], "BLOCKED")

    def test_failed_recheck_is_not_delivery(self):
        value = self.run_case(bad_patch=True)
        self.assertTrue(value["changed"])
        self.assertFalse(value["oracle_pass"] or value["delivered"])
        self.assertEqual(value["checks"], [1, 1])
        self.assertEqual(value["answer"], "CHECK_FAILED")
        self.assertEqual(value["exit"], 0)

    def test_final_claim_is_not_delivery(self):
        value = self.run_case(premature=True)
        self.assertEqual(value["answer"], "VERIFIED")
        self.assertEqual((value["requests"], value["exit"]), (1, 0))
        self.assertFalse(value["changed"] or value["oracle_pass"] or value["delivered"])
        self.assertEqual(value["checks"], [])

    def test_journal_preserves_current_blocking_policy(self):
        if not STORE:
            self.skipTest("SQLite was not enabled for this build")
        for memory in ("keep", "decision", "checkpoint"):
            with self.subTest(memory=memory):
                value = self.run_case(store=True, memory=memory)
                self.assertEqual(value["checks"], [1])
                self.assertEqual(value["requests"], 4)
                self.assertTrue(value["journal_blocked"])
                self.assertEqual(value["memory_error"], "archive")
                self.assertFalse(value["changed"] or value["oracle_pass"] or value["delivered"])
                self.assertEqual(value["exit"], 1)
                self.assertEqual(value["host"]["has_finish"], 0)


if __name__ == "__main__":
    PEER = Path(sys.argv.pop(1)).resolve()
    CHAT = "--chat" in sys.argv
    STORE = "--store" in sys.argv
    sys.argv = [arg for arg in sys.argv if arg not in ("--chat", "--store")]
    unittest.main()
