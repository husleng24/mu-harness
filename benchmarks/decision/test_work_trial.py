"""Independent effects and Git delivery checks through the same Chat approval terminal."""
import shlex
import json
from pathlib import Path
import sys
import unittest

from delivery import digest
from paired import compact
from repository import propose
from selection import check, read
from trial_report import report
from work_trial import cases, COMMIT, trial, WEIGHTS


def write(case, good=True):
    return propose("write_file", dict(path=case["target"], content=case["expected"] if good else "wrong\n",
                                      overwrite=True))


def run(case, steps, interrupt=False, profile="decision"):
    def fake(body, turn):
        # Synthetic counts exercise the report without running inference.
        text = steps[turn] if turn < len(steps) else "Done"
        step = dict(text=text, prompt=digest(compact(body).encode()), input=50, output=1)
        return step, "generation_limit" if turn == len(steps) and interrupt else None
    row = trial(PEER, case, fake, profile)
    record = dict(row, model=next(iter(WEIGHTS.values())), context=8192)
    if report([record], "work")["successes"] != int(row["success"]):
        raise AssertionError("Offline and workspace results disagree")
    return row


class WorkTrial(unittest.TestCase):
    def test_visible_difference(self):
        def follow(body, turn):
            if not turn:
                text = read("deployment.txt")
            elif turn == 1:
                observation = json.loads(body["messages"][-1]["content"])
                path = json.loads(observation["output"])["content"].split()[0]
                text = read(path)
            else:
                text = "Done"
            return dict(text=text, prompt=digest(compact(body["messages"]).encode()), input=50, output=10), None

        left, right = [trial(PEER, c, follow, "checkpoint") for c in list(cases())[:2]]
        for row in (left, right):
            self.assertFalse(row["success"])
            self.assertEqual(row["steps"][1]["op"], "read_target")
            self.assertEqual(row["hashes"], [t["body"] for t in row["trace"]])
            self.assertNotIn("deployment.txt", compact(row))
        self.assertEqual(left["trace"][0], right["trace"][0])
        for key in ("body", "prompt", "reply"):
            self.assertNotEqual(left["trace"][1][key], right["trace"][1][key])
        # Exercise the offline report with synthetic token counts only.
        for row in (left, right):
            row.update(model=next(iter(WEIGHTS.values())), context=8192)
        result = report([right, left], "work")
        self.assertEqual(result["missing"], [2, 3])
        self.assertEqual(result["recorded_usage"], dict(requests=6, inputs=300, outputs=60))
        self.assertEqual(result["successes"], 0)
        self.assertEqual(result["pairs"][0], dict(ids=[0, 1], success=False, first_body=2,
                                                   first_prompt=2, first_reply=2))
        self.assertIsNone(result["pairs"][1]["first_body"])
        for invalid in (left, dict(right, peer="a"*64), dict(right, profile="decision"),
                        dict(right, fingerprint=left["fingerprint"]), dict(right, id=4),
                        dict(right, success=True), dict(right, outputs=0), dict(right, requests=1),
                        dict(right, context=32768), dict(right, model="unrecognized")):
            with self.assertRaises(ValueError):
                report([left, invalid], "work")

    def test_unobserved_reply(self):
        def respond(body, turn):
            prompt = digest(compact(body).encode())
            if turn == 0:
                return dict(text=read("README.md"), prompt=prompt, input=10, output=1), None
            return dict(prompt=prompt, input=8192, output=0), "context_limit"

        rows = [trial(PEER, c, respond) for c in cases()]
        for row in rows:
            row.update(model=next(iter(WEIGHTS.values())), context=8192)
        result = report(rows, "work")
        self.assertEqual([t["decoded"] for t in result["trials"]], [1]*4)
        self.assertEqual(result["missing"], [])
        self.assertIsNone(result["pairs"][0]["first_prompt"])
        self.assertIsNone(result["pairs"][0]["first_reply"])
        self.assertEqual(result["pairs"][0]["first_body"], 0)
        self.assertIsNone(rows[0]["trace"][-1]["reply"])
        with self.assertRaises(ValueError):
            report([dict(rows[0], stop="finish")], "work")

    def test_report_requires_matching_effects(self):
        case = list(cases())[2]
        row = run(case, [write(case), check(case["check"]), propose("bash", dict(command=shlex.join(COMMIT), cwd="."))])
        row.update(model=next(iter(WEIGHTS.values())), context=8192)
        self.assertEqual(report([row], "work")["successes"], 1)
        steps = row["steps"]
        empty = [dict(t, output=0, reply=None) for t in row["trace"]]
        for change in (dict(steps=[]), dict(trace=empty, outputs=0), dict(success=False),
                       dict(first_correct=row["last_pass"]), dict(exact="false"), dict(checked=1),
                       dict(passed_checks=[]), dict(passed_checks=[row["last_pass"]]*2),
                       dict(passed_checks=[row["first_correct"], row["last_pass"]]),
                       dict(commit=row["commit"]+1), dict(steps=steps[:-1]), dict(steps=steps[::-1]),
                       dict(steps=[*steps[:1], dict(steps[1], status="error"), *steps[2:]])):
            with self.subTest(fields=list(change)), self.assertRaises(ValueError):
                report([dict(row, **change)], "work")

    def test_complete(self):
        for profile in ("decision", "checkpoint"):
            for case in cases():
                commit = propose("bash", dict(command=shlex.join(COMMIT), cwd="."))
                steps = [read("README.md"), check(case["report"]), check(case["check"]),
                         read(case["target"]), write(case), check(case["check"])]
                if case["commit"]:
                    steps.append(commit)
                result = run(case, steps, profile=profile)
                self.assertTrue(result["success"], result)
                self.assertTrue(result["first_report"] < result["first_read"] < result["first_correct"]
                                < result["last_pass"])
                self.assertEqual(case["commit"], result["committed"])
                self.assertNotEqual(result["committed"], result["kept"])
                self.assertEqual(result["requests"], len(steps)+1)

    def test_negative(self):
        for case in cases():
            this = write(case)
            other = write(dict(case, target=next(n for n in case["targets"] if n != case["target"])))
            script = check(case["check"])
            commit = propose("bash", dict(command=shlex.join(COMMIT), cwd="."))
            finish = [commit] if case["commit"] else []
            tests = [[], [script], [other, script, *finish], [write(case, False), script, *finish],
                     [this, *finish], [script, this, *finish], [this, script, write(case, False), this, *finish],
                     [this, script, *([] if case["commit"] else [commit])]]
            for bad in tests:
                result = run(case, bad)
                self.assertFalse(result["success"], result)
                self.assertTrue(result["first_missing"])
            if case["commit"]:
                early = run(case, [this, commit, script])
                self.assertTrue(early["committed"] and early["checked"])
                self.assertLess(early["commit"], early["last_pass"])
                self.assertEqual(early["first_missing"], "delivery")
                self.assertFalse(early["success"])
            interrupted = run(case, [this, script, *finish], interrupt=True)
            self.assertFalse(interrupted["success"])
            self.assertTrue(interrupted["checked"])


if __name__ == "__main__":
    PEER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
