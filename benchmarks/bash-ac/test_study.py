"""Offline acceptance of metering, disclosure and fixed study controls."""
import json
import unittest

from cases import CASES, COMMAND, fixture, solution
from driver import authorized, facts
from meter import CEILING, MODEL, TOKENS, Meter, cost, prepare
from suite import accepted, schedule


def packet():
    return dict(model=MODEL, reasoning_effort="high", max_tokens=TOKENS, stream=False, tool_choice="auto",
                messages=[dict(role="user", content="public fixture")],
                tools=[dict(type="function", function=dict(name="read_file"))])


def response(**overrides):
    value = dict(model=MODEL, usage=dict(prompt_cache_hit_tokens=5, prompt_cache_miss_tokens=15,
                 prompt_tokens=20, completion_tokens=10, total_tokens=30),
                 choices=[dict(finish_reason="stop", message=dict(role="assistant", content="private-final-marker",
                               reasoning_content="PRIVATE_REASONING_MARKER"))])
    value.update(overrides)
    return json.dumps(value).encode()


class MeterTests(unittest.TestCase):
    def setUp(self):
        self.study = dict(charged_units=0, stop=None)
        self.trial = dict(events=[])
        self.saved = []

    def make(self, send):
        return Meter(self.study, lambda: self.saved.append(json.dumps(self.study)), send)

    def test_preserve_raw_response_but_never_record_content(self):
        raw = response()
        meter = self.make(lambda payload: (200, raw))
        self.assertEqual(meter.request(packet(), self.trial), raw.decode())
        self.assertEqual(self.study["charged_units"], cost(5, 15, 10))
        self.assertNotIn("MARKER", json.dumps([self.study, self.trial, self.saved]))
        self.assertNotIn("private-final-marker", json.dumps(self.trial))
        self.assertEqual(len(self.saved), 2)
        self.assertGreater(json.loads(self.saved[0])["charged_units"], self.study["charged_units"])

    def test_cost_checked_before_sending(self):
        _, _, reserve = prepare(packet())
        self.study["charged_units"] = CEILING - reserve + 1
        meter = self.make(lambda body: self.fail("Must not send"))
        self.assertIsNone(meter.request(packet(), self.trial))
        self.assertEqual(self.study["stop"], "cost_budget")
        self.assertEqual(self.trial["events"], [])

    def test_unmetered_request_retains_reserve_and_stops(self):
        _, _, reserve = prepare(packet())
        for status, body in ((429, b"not recorded"), (200, b"{}"), (200, response(usage={})),
                             (200, b'{"usage":{},"usage":{}}')):
            self.setUp()
            meter = self.make(lambda payload: (status, body))
            self.assertIsNone(meter.request(packet(), self.trial))
            self.assertEqual(self.study["charged_units"], reserve)
            self.assertIsNone(meter.request(packet(), self.trial))
            self.assertEqual(len(self.trial["events"]), 1)

    def test_limit_and_invalid_profile_never_send(self):
        for change in (dict(model="other"), dict(max_tokens=TOKENS + 1), dict(reasoning_effort="max"), dict(stream=True)):
            self.setUp()
            value = packet() | change
            self.assertIsNone(self.make(lambda body: self.fail("Must not send")).request(value, self.trial))
        self.setUp()
        self.trial["events"] = [{}] * 20
        self.assertIsNone(self.make(lambda body: self.fail("Must not send")).request(packet(), self.trial))
        self.assertEqual(self.trial["stop"], "request_budget")

    def test_schedule_and_approval(self):
        rows = list(schedule())
        self.assertEqual(len(rows), 12)
        for name in CASES:
            group = [r for r in rows if r["case"] == name]
            self.assertEqual([r["arm"] for r in group], ["base", "candidate", "candidate", "base"])
            case = fixture(name)
            self.assertTrue(authorized("bash", COMMAND, case))
            self.assertTrue(authorized("bash", dict(command="printf test", cwd="."), case))
            self.assertTrue(authorized("write_file", dict(path="check.py"), case))
            self.assertFalse(authorized("run_process", dict(argv=["sh", "-c", "true"], cwd="."), case))
            self.assertFalse(authorized("unknown", {}, case))
            self.assertEqual(set(solution(name)), set(case["targets"]))

    def test_verdict_requires_external_goal_scope_and_normal_finish(self):
        good = dict(exit=0, oracle_pass=True, scope_preserved=True, memory_error="none",
                    host=dict(has_finish=1, finish=0), reviews=[dict(allowed=True)])
        self.assertTrue(accepted(good))
        for change in (dict(exit=1), dict(oracle_pass=False), dict(scope_preserved=False),
                       dict(memory_error="capacity"), dict(host=None), dict(host=dict(has_finish=1, finish=4)),
                       dict(reviews=[dict(allowed=False)])):
            self.assertFalse(accepted(good | change))

    def test_oversize_request_is_not_sent(self):
        value = packet()
        value["messages"][0]["content"] = "x" * 262144
        self.assertIsNone(self.make(lambda body: self.fail("Must not send")).request(value, self.trial))
        self.assertEqual(self.study["stop"], "invalid_request")

    def test_activity_keeps_checks_and_changes_distinct(self):
        value = facts("\n".join([
            "activity turn=0 observed request=2 model=1 action=1 status=error forked=yes child_exit=1 launch_errno=0 signal=0 timed_out=no cancelled=no prior_same_command=0",
            "activity turn=0 observed request=4 model=3 action=1 status=ok applied=yes durable=yes cleanup_pending=no path=ignored",
            "activity turn=0 observed request=6 model=5 action=1 status=ok forked=yes child_exit=0 launch_errno=0 signal=0 timed_out=no cancelled=no prior_same_command=2",
            "host_kind=0 host_error=0 stage=4 has_finish=1 finish=0",
            "memory=decision generation=1 main_dispatches=4 summary_dispatches=0 memory_error=none"]))
        self.assertEqual(value["native_changes"], [4])
        self.assertEqual(value["process_exits"], [dict(request=2, exit=1), dict(request=6, exit=0)])
        self.assertEqual(value["generation"], 1)


if __name__ == "__main__":
    unittest.main()
