"""Keep hidden CTRF names, messages, and values out of the host log."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

import grader_diagnostics as d


class Diagnosis(unittest.TestCase):
    def test_summary(self):
        private = "private-sentinel"
        report = dict(results=dict(tests=[
            dict(name=private, status="passed", duration=23),
            dict(name=private, status="failed", message=private+" Exceeded timeout of 30000 ms"),
            dict(status="failed", trace="connect ECONNREFUSED "+private),
            dict(status="failed", message=private),
            dict(status="failed", message=private+" EACCES"),
            dict(status="skipped", message=private)]))
        result = d.summarize(report)
        self.assertNotIn(private, json.dumps(result))
        self.assertEqual(result, {"passed": 1, "timeout": 1, "service": 1, "other": 1, "filesystem": 1,
                                  "skipped": 1})

    def test_final_report_locations(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder/"reports").mkdir()
            outcome = dict(results=dict(tests=[dict(status="failed", message="private Timeout")]))
            (folder/"reports"/"base_ctrf.json").write_text(json.dumps(outcome))
            (folder/"test-stdout.txt").write_text("private ECONNRESET")
            out = io.StringIO()
            with redirect_stdout(out):
                d.diagnose(folder)
            self.assertIn('{"timeout": 1}', out.getvalue())
            self.assertIn('["service"]', out.getvalue())
            self.assertNotIn('private', out.getvalue())

    def test_nonstandard(self):
        for data in [None, {}, dict(results=3), dict(results=dict(tests=[{}]))]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                d.summarize(data)

    def test_run_log_redaction(self):
        result = d.signals("private assertion.js EACCES ECONNRESET 429\nsome private Error: ETIMEDOUT")
        self.assertEqual(set(result), {"filesystem", "service", "timeout"})


if __name__ == "__main__":
    unittest.main()
