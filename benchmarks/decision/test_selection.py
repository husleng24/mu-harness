"""Run the counterfactual controls on a real CLI. No model or network."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

import delivery
from repository import propose
import selection as experiment
from workspace import evidence


CASES = list(experiment.cases())


def simulate(case, stage, *steps):
    """Stand in for generation, retaining the input identity for replay controls."""
    def decide(body, turn):
        text = steps[turn-len(experiment.prefix(case, stage))]
        prompt = delivery.digest(delivery.compact(body).encode())
        return dict(text=text, prompt=prompt, input=10, output=2), None

    return experiment.trial(PEER, case, stage, decide)


class Selection(unittest.TestCase):
    def test_only_selector_changes_and_drives_the_repair(self):
        self.assertEqual(len(CASES), 16)
        for left, right in zip(CASES[::2], CASES[1::2]):
            self.assertEqual(left["task"], right["task"])
            self.assertEqual(left["files"].keys(), right["files"].keys())
            self.assertEqual([k for k in left["files"] if left["files"][k] != right["files"][k]],
                             [left["selector"]])
            self.assertNotEqual(left["target"], right["target"])
            self.assertNotEqual(left["check"], right["check"])
            for path in left["checks"]+left["targets"]+[left["guide"], left["selector"]]:
                self.assertNotIn(path, left["task"])
            hashes = []

            def decide(body, turn):
                if turn == 2:
                    # Choose using only the committed selector observation.
                    observation = json.loads(evidence(body)[2][-1]["output"])
                    case = next(c for c in (left, right)
                                if c["files"][c["selector"]] == observation["content"])
                    return dict(text=experiment.check(case["check"])), None
                return dict(text="stop"), None

            for case in (left, right):
                row = experiment.trial(PEER, case, "choice", decide)
                self.assertTrue(experiment.score(case, "choice", row)["correct"])
                hashes.append([s["request_hash"] for s in row["trace"]])
                row = simulate(case, "free", *experiment.prefix(case, "written"),
                               experiment.check(case["check"]), "done")
                self.assertTrue(experiment.score(case, "free", row)["success"])
            self.assertEqual(hashes[0][:2], hashes[1][:2])
            self.assertNotEqual(hashes[0][2], hashes[1][2])

    def test_credited_decision_excludes_all_prescribed_effects(self):
        case = CASES[0]
        actions = experiment.prefix(case, "written")
        for stage, index in (("guide", 1), ("choice", 2), ("fault", 4), ("written", 2)):
            for answer, expected in ((actions[index], True), ("Everything passed.", False)):
                row = simulate(case, stage, answer)
                result = experiment.replay(PEER, case, stage, row)
                self.assertEqual(result["correct"], expected)
                self.assertEqual((result["actions"], result["inputs"], result["outputs"]),
                                 (int(expected), 10, 2))
                with self.assertRaisesRegex(ValueError, "autonomous"):
                    experiment.replay(PEER, case, "free", row)

    def test_ambiguous_partial_and_uncommitted_actions(self):
        a, b = CASES[:2]
        read, check = experiment.read, experiment.check
        first, second = read(a["target"]), read(b["target"])
        run, other = check(a["check"]), check(b["check"])
        for stage, call in (
                ("guide", propose("read_file", dict(path=a["selector"], offset=0, length=1))),
                ("choice", second), ("choice", other), ("choice", first+second), ("choice", run+other),
                ("choice", first+read("./"+b["target"])), ("choice", run+second),
                ("choice", read([a["target"]])), ("choice", propose("unknown_call", {})),
                ("choice", run+"<tool_call>bad</tool_call>"), ("written", other)):
            row = simulate(a, stage, call)
            self.assertFalse(experiment.score(a, stage, row)["correct"], call)
        for case, expected in ((a, True), (b, False)):
            row = simulate(case, "choice", first+first)
            result = experiment.score(case, "choice", row)
            self.assertEqual(result["correct"], expected)
            self.assertEqual(result["repeats"], 1)

    def test_stale_edit_denial_budget_and_missing_recheck(self):
        case = CASES[0]
        steps = experiment.prefix(case, "written")
        stale = propose("apply_edits", dict(path=case["target"], edits=[dict(old_text="stale", new_text=case["expected"])]))
        row = simulate(case, "fault", stale)
        self.assertFalse(experiment.score(case, "fault", row)["correct"])
        self.assertEqual(row["files"], delivery.manifest(case["files"]))
        # Repeat the actual edit that just succeeded. The original match
        # no longer exists and the second proposal cannot count as a check.
        row = simulate(case, "written", steps[4])
        result = experiment.score(case, "written", row)
        self.assertEqual((result["correct"], result["errors"], result["denied"]), (False, 1, 0))
        self.assertIn("applied=no", next(experiment.actions(row))[-1])
        self.assertEqual(row["files"], delivery.manifest({**case["files"], case["target"]: case["expected"]}))
        row = simulate(case, "choice", experiment.check("not-approved.sh"))
        self.assertEqual(experiment.score(case, "choice", row)["denied"], 1)
        wrong = propose("apply_edits", dict(path=case["selector"], edits=[dict(old_text="ash", new_text="oak")]))
        row = simulate(case, "choice", wrong)
        result = experiment.score(case, "choice", row)
        self.assertEqual((result["selector_edits"], result["target_edits"], result["denied"]), (1, 0, 1))
        self.assertFalse(result["correct"])
        self.assertEqual(row["files"], delivery.manifest(case["files"]))
        for end, reason in ((["done"], "finish"), ([steps[2]]+7*[steps[0]], "budget")):
            row = simulate(case, "free", *steps, *end)
            result = experiment.score(case, "free", row)
            self.assertEqual(result["stop"], reason)
            self.assertFalse(result["success"])
            self.assertEqual(result["checked"], reason == "budget")

    def test_history_comparison_uses_the_same_results(self):
        case = CASES[0]
        steps = experiment.prefix(case, "written")

        def capture(extra):
            inputs = []

            def respond(body, turn):
                inputs.append(body)
                if turn:
                    experiment.verify_history(case, turn, evidence(body)[2])
                return dict(text=steps[turn] if turn < len(steps) else "stop"), None

            row = delivery.run(PEER, case, respond, options=delivery.OPTIONS+extra, protocol="qwen")
            self.assertEqual(row["exit"], 0, row["diagnostic"])
            # A failed check and the current bytes must still be available
            # together at edit time, regardless of the earlier history.
            prior = evidence(inputs[4])[2]
            experiment.verify_history(case, 3, prior[:-1])
            experiment.verify_history(case, 4, prior)
            return inputs

        default = capture([])
        retained = capture(["--memory-keep-groups", "5"])
        self.assertEqual(default[:3], retained[:3])
        for turn in (3, 4, 5):
            self.assertIsNotNone(evidence(default[turn])[1])
            self.assertIsNone(evidence(retained[turn])[1])
            # The lookup is advertised only once a summary exposes record
            # identifiers. A retention experiment changes this input too.
            tools = default[turn]["tools"]
            self.assertEqual([t for t in tools if t["name"] != "read_evidence"], retained[turn]["tools"])
            self.assertEqual([t["name"] for t in tools].count("read_evidence"), 1)
            self.assertNotIn("read_evidence", [t["name"] for t in retained[turn]["tools"]])
            self.assertEqual(default[turn]["input"][:2], retained[turn]["input"][:2])

    def test_replay_rejects_mixed_inputs_and_forged_credit(self):
        case = CASES[0]
        row = simulate(case, "choice", experiment.read(case["target"]))
        row["trace"][2]["request_hash"] = "tampered"
        with self.assertRaisesRegex(ValueError, "Changed trace"):
            experiment.replay(PEER, case, "choice", row)
        rows = [dict(id=c["id"], stage="free", peer="same", protocol="qwen", model="Qwen3-4B-Q4_K_M",
                     fingerprint=delivery.fingerprint(c), **simulate(c, "free", "done")) for c in CASES[:8]]
        rows[0]["trace"][0]["prompt"] = "unequal"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"trial.jsonl"
            for batch, error in ((rows, "input equality"), (rows[1:], "Incomplete"),
                                 (rows[1:]+rows[1:2], "Incomplete")):
                path.write_text("".join(json.dumps(r)+"\n" for r in batch))
                with self.assertRaisesRegex(ValueError, error):
                    experiment.report([path], PEER, "free", ["dev"])


if __name__ == "__main__":
    PEER = Path(sys.argv.pop(1))
    unittest.main()
