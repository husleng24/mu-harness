"""Offline contract checks; no network, key or Docker is needed."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from fixtures import fixture, grade, schedule
from meter import COST_LIMIT, MODEL, Meter, unique
from run import Journal
from report import summarize
from snapshot import collect


def body(arm="base"):
    names = ["read_file", "write_file", "apply_edits", "bash", "read_job"] if arm == "base" else ["bash", "read_job"]
    return dict(model="local", reasoning_effort="low", max_tokens=4096, stream=False, tool_choice="auto",
                tools=[dict(type="function", function=dict(name=n)) for n in names],
                messages=[dict(role="user", content="synthetic task")])


def response():
    return dict(model=MODEL, usage=dict(prompt_tokens=10, prompt_cache_hit_tokens=2,
        prompt_cache_miss_tokens=8, completion_tokens=3, total_tokens=13),
        choices=[dict(finish_reason="stop", message=dict(role="assistant", content="done", reasoning_content="PRIVATE_CONTROL"))])


class Study(unittest.TestCase):
    def setUp(self):
        self.rows, self.sent = [], []
        self.reply = response()

        def send(payload):
            self.sent.append(json.loads(payload))
            return 200, json.dumps(self.reply).encode()

        self.meter = Meter(send, self.rows.append)

    def test_native_response_and_public_meter(self):
        self.assertEqual(self.meter.request(body(), "cafe-east", "base"), self.reply)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0]["model"], MODEL)
        self.assertEqual(self.sent[0]["reasoning_effort"], "low")
        self.assertNotIn("PRIVATE_CONTROL", json.dumps(self.rows))
        self.assertEqual(self.rows[-1]["units"], 2*4+8*200+3*800)
        self.assertEqual([r["kind"] for r in self.rows], ["attempt", "usage"])

    def test_request_invariants(self):
        for field, value in (("model", "other"), ("reasoning_effort", "max"), ("max_tokens", 4097),
                             ("stream", True), ("tool_choice", "none"), ("tools", []), ("messages", [])):
            with self.subTest(field=field):
                data = body(); data[field] = value
                meter = Meter(lambda _: self.fail("Unexpected send"), self.rows.append)
                self.assertIsNone(meter.request(data, "cafe-east", "base"))
                self.assertEqual(meter.stop, "invalid_request")
        self.assertIsNone(self.meter.request(body(), "cafe-east", "lean"))
        self.assertFalse(self.sent)

    def test_usage_is_mandatory_and_cannot_retry(self):
        for key, value in (("prompt_tokens", 11), ("completion_tokens", 4097),
                           ("prompt_cache_hit_tokens", -1), ("total_tokens", None)):
            with self.subTest(key=key):
                reply = response(); reply["usage"][key] = value
                sent = []
                meter = Meter(lambda p: (sent.append(p) or (200, json.dumps(reply).encode())), self.rows.append)
                self.assertIsNone(meter.request(body(), "cafe-east", "base"))
                self.assertIsNone(meter.request(body(), "cafe-west", "base"))
                self.assertEqual(len(sent), 1)
                self.assertEqual(meter.stop, "transport_protocol_or_metering")

    def test_limits_before_send(self):
        for field, value in (("attempts", 128), ("units", COST_LIMIT), ("trials", {"cafe-east:base": 16})):
            meter = Meter(lambda _: self.fail("Budget overrun"), self.rows.append)
            setattr(meter, field, value)
            self.assertIsNone(meter.request(body(), "cafe-east", "base"))
            self.assertFalse(self.rows)

    def test_threshold_can_be_crossed_once(self):
        self.meter.units = COST_LIMIT-1
        self.assertIsNotNone(self.meter.request(body(), "cafe-east", "base"))
        self.assertIsNone(self.meter.request(body(), "cafe-west", "base"))
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.meter.stop, "cost_budget")

    def test_log_failure_prevents_send(self):
        def fail(_):
            raise OSError("No evidence space")
        meter = Meter(lambda _: self.fail("Unlogged send"), fail)
        with self.assertRaises(OSError):
            meter.request(body(), "cafe-east", "base")

    def test_reject_duplicate_and_transport_failure(self):
        for reply in (b'{"usage":{},"usage":{}}', b'not JSON'):
            meter = Meter(lambda _: (200, reply), self.rows.append)
            self.assertIsNone(meter.request(body(), "cafe-east", "base"))
            self.assertTrue(meter.stop)
        meter = Meter(lambda _: (401, b''), self.rows.append)
        self.assertIsNone(meter.request(body(), "cafe-east", "base"))
        self.assertTrue(meter.stop)

    def test_undeclared_calls_are_recorded_not_repaired(self):
        self.reply["choices"][0].update(finish_reason="tool_calls", message=dict(role="assistant", content=None,
            tool_calls=[dict(id="a", type="function", function=dict(name="read_file", arguments="{}"))]))
        self.assertEqual(self.meter.request(body("lean"), "cafe-east", "lean"), self.reply)
        self.assertEqual(self.rows[-1]["undeclared"], ["read_file"])

    def test_schedule_and_independent_grading(self):
        self.assertEqual(len(schedule()), 8)
        self.assertEqual(len(set(schedule())), 8)
        for name, _ in schedule():
            data = fixture(name)
            self.assertFalse(grade(name, data["files"], False, True)["delivered"])
            self.assertTrue(grade(name, data["expected"], False, True)["delivered"])
            self.assertFalse(grade(name, data["expected"], False, False)["delivered"])
            self.assertFalse(grade(name, data["expected"], True, True)["delivered"])
            modified = copy.deepcopy(data["expected"])
            modified["check.py"] = "print('CHECK_OK')\n"
            self.assertFalse(grade(name, modified, False, True)["delivered"])
            modified = copy.deepcopy(data["expected"])
            modified["extra"] = "unrequested"
            self.assertFalse(grade(name, modified, False, True)["delivered"])

    def test_report_recomputes_delivery_and_usage(self):
        rows = []
        meter = Meter(lambda _: (200, json.dumps(response()).encode()), rows.append)
        for arm in ("base", "lean"):
            rows.append(dict(kind="trial_start", case="cafe-east", arm=arm))
            meter.request(body(arm), "cafe-east", arm)
            files = fixture("cafe-east")["expected"]
            result = dict(exit=0, error=None, diagnostic="has_finish=1 finish=0", reviews=[])
            rows.append(dict(kind="trial_result", case="cafe-east", arm=arm, files=files, complete=True,
                             concurrent_edit=False, result=result, **grade("cafe-east", files, False, True)))
        for row in rows:
            row["mode"] = "paid"
        self.assertEqual([r["delivered"] for r in summarize(rows)], [1, 1])
        bad = copy.deepcopy(rows); bad[-1]["delivered"] = False
        with self.assertRaises(ValueError): summarize(bad)
        bad = [r for r in rows if not (r["kind"] == "usage" and r["attempt"] == 1)]
        with self.assertRaises(ValueError): summarize(bad)
        bad = copy.deepcopy(rows); bad[2]["units"] += 1
        with self.assertRaises(ValueError): summarize(bad)
        bad = copy.deepcopy(rows); bad[0]["mode"] = "preflight"
        with self.assertRaises(ValueError): summarize(bad)

    def test_unknown_usage_is_not_zero_cost(self):
        rows = [dict(mode="paid", kind="trial_start", case="cafe-east", arm="base"),
                dict(mode="paid", kind="attempt", attempt=1, case="cafe-east", arm="base", turn=1,
                     request_bytes=1, common_input_sha256="control")]
        result = summarize(rows)[0]
        self.assertEqual(result["unknown_usage"], 1)
        self.assertIsNone(result["peak_estimate_cny"])
        self.assertEqual(result["ungraded"], 1)

    def test_workspace_collection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for path, text in fixture("cafe-east")["expected"].items():
                dest = root/path; dest.parent.mkdir(parents=True, exist_ok=True); dest.write_text(text)
            self.assertEqual(collect(root), fixture("cafe-east")["expected"])
            (root/"extra").symlink_to("selection.txt")
            with self.assertRaises(ValueError): collect(root)
            (root/"extra").unlink()
            (root/"extra").write_bytes(b"x"*262145)
            with self.assertRaises(ValueError): collect(root)

    def test_frozen_paid_evidence(self):
        archive = Path(__file__).resolve().parents[1]/"evidence"/"132"/"data"
        raw = (archive/"trials.jsonl").read_bytes()
        self.assertNotIn(b'"reasoning_content"', raw)
        rows = [json.loads(line, object_pairs_hook=unique) for line in raw.splitlines()]
        expected = [json.loads(line) for line in (archive/"totals.jsonl").read_text().splitlines()]
        self.assertEqual(summarize(rows), expected)
        self.assertEqual(sum(r["requests"] for r in expected), 55)
        self.assertEqual(sum(r["delivered"] for r in expected), 8)
        self.assertTrue(all(r["call_and_observation_counts_match"] for r in expected))

    def test_journal_is_exclusive(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"data.jsonl"
            record = Journal(path, "preflight")
            record(dict(kind="control")); record.file.close()
            self.assertEqual(json.loads(path.read_text())["mode"], "preflight")
            with self.assertRaises(FileExistsError):
                Journal(path, "paid")


if __name__ == "__main__":
    unittest.main()
