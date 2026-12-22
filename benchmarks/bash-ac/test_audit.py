"""Synthetic accounting records, not executed repairs or model evidence."""
import copy
import unittest

from audit import REGISTRY, audit
from suite import schedule


def fixture():
    positions = list(schedule())
    for row in positions:
        row["state"] = "finished"
        row["events"] = [dict(state="metered", declared_tools=sorted(REGISTRY) if row["arm"] == "base" else ["bash"],
                              hit=2, miss=3, input=5, output=5, charged_units=4608, reserved_units=100000,
                              request_bytes=1000, declaration_bytes=500, tools=[])]
        row["result"] = dict(exit=0, oracle_pass=True, scope_preserved=True, memory_error="none",
                             host=dict(has_finish=1, finish=0), reviews=[], accepted=True, requests=1,
                             request_hashes=["0" * 64], first_messages_sha256="0" * 64,
                             tool_errors=0, tool_denials=0, observations=0, elapsed_ms=10,
                             model_seen_feedback=dict(bytes=0, truncated_results=0))
    return dict(runtime="70ed6021662d4f83ae5a0d65984ee2b4fe3f1eea", model="deepseek-flash", effort="high",
                memory="keep", requests_per_trial=20, steps_per_trial=64, output_cap=8192,
                ceiling_units=1_000_000_000, charged_units=12 * 4608, stop=None, positions=positions)


class AuditTests(unittest.TestCase):
    def test_recomputes_both_arms(self):
        result = audit(fixture())
        for arm in ("base", "candidate"):
            self.assertEqual(result["totals"][arm]["units"], 6 * 4608)
            self.assertEqual(result["totals"][arm]["accepted"], 6)

    def test_rejects_accounting_registry_verdict_and_schedule_damage(self):
        mutations = [lambda s: s["positions"][0]["events"][0].update(charged_units=4609),
                     lambda s: s["positions"][0]["result"].update(accepted=False),
                     lambda s: s["positions"][1]["events"][0].update(declared_tools=["bash", "read_file"]),
                     lambda s: s["positions"][0].update(sample=2),
                     lambda s: s["positions"][0]["events"][0].update(output=8193)]
        for mutate in mutations:
            study = copy.deepcopy(fixture())
            mutate(study)
            with self.assertRaises(AssertionError):
                audit(study)


if __name__ == "__main__":
    unittest.main()
