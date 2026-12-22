"""Offline controls for the two redacted, immutable Flash studies."""
import unittest

import flash_report as subject


class Report(unittest.TestCase):
    def setUp(self):
        self.data = (subject.HERE/"evidence"/"flash-low"/"125.zip").read_bytes()
        self.header, self.rows = subject.read_archive(125, self.data)

    def test_frozen_studies(self):
        result = subject.report()
        self.assertEqual((result["calls"], result["peak_units"]), (412, 74506384))
        first, second = (result["studies"][k] for k in ("123", "125"))
        self.assertEqual((first["learn"], first["extra"]), (18, 18))
        for arm, strict, checked, commits, denied in (
            (first["existing"], 10, 8, 4, 14), (first["versions"], 13, 8, 3, 15),
            (second["hidden"], 2, 8, 7, 16), (second["visible"], 8, 8, 8, 0),
        ):
            self.assertEqual((arm["success"], arm["checked"], arm["verified_commit"], arm["denied"]),
                             (strict, checked, commits, denied))
        self.assertEqual((second["gained"], second["lost"]), ([0, 2, 3, 4, 5, 6], []))
        self.assertEqual((second["hidden"]["same_turn"], second["hidden"]["later_turn"]), (3, 10))

    def test_rejects_changed_or_swapped_archive(self):
        for number, data in ((125, self.data[:-1]), (123, self.data)):
            with self.assertRaisesRegex(ValueError, "archive"):
                subject.read_archive(number, data)

    def test_journal(self):
        events = self.rows["http"]
        for log in (events[:-1], [*events[:2], *events[:-2]], [events[0], dict(events[1], seq=2), *events[2:]]):
            with self.assertRaises(ValueError):
                subject.metered(log, self.header)
        for header in (dict(self.header, units=1), dict(self.header, max_units=1)):
            with self.assertRaises(ValueError):
                subject.metered(events, header)

    def test_wrong_trace(self):
        self.rows["dev-00-visible"][1]["trace"][0]["seq"] = 1
        with self.assertRaisesRegex(ValueError, "reordered"):
            subject.summarize(125, self.header, self.rows)

    def test_command_and_effects(self):
        row = self.rows["dev-03-hidden"][1]
        # A post-commit check coexists with a valid pre-commit check even on a strict failure.
        totals = subject.inspect(row)
        self.assertEqual((totals["verified_commit"], totals["rechecked"], totals["success"]), (1, 1, 0))
        cmd, *rest = row["commands"]
        for change in (dict(verified_before_commit=False), dict(verified_after_commit=False),
                       dict(passed_checks=[row["last_pass"]]), dict(commands=rest),
                       dict(commands=[dict(cmd, approved=not cmd["approved"]), *rest]),
                       dict(denied_reviews=0), dict(denied=0), dict(receipts=row["receipts"][1:])):
            with self.subTest(fields=list(change)), self.assertRaises(ValueError):
                subject.inspect(dict(row, **change))

    def test_evidence_and_totals(self):
        row = self.rows["dev-00-visible"][1]
        for change in (dict(evidence=False), dict(fixed=False), dict(clean=False), dict(off_target=1)):
            with self.subTest(fields=list(change)), self.assertRaises(ValueError):
                subject.inspect(dict(row, **change))
        row["outputs"] -= 1
        with self.assertRaisesRegex(ValueError, "usage"):
            subject.summarize(125, self.header, self.rows)


if __name__ == "__main__":
    unittest.main()
