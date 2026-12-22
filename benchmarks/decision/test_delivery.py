"""Offline controls for independent delivery scoring. No model, account or network."""
import shlex
from pathlib import Path
import sys
import tempfile
import unittest

import delivery
from agent import render, reply
from repository import propose
from workspace import evidence


def read(path):
    return propose("read_file", dict(path=path, offset=0, length=4096))


def write(path, content):
    return propose("write_file", dict(path=path, content=content, overwrite=True))


def check(script):
    return propose("bash", dict(command=shlex.join(["sh", script]), cwd="."))


class Delivery(unittest.TestCase):
    def test_gain_needs_new_pairs_in_both_splits_without_losses(self):
        def scores(*solved):
            return [dict(id=c["id"], split=c["split"], valid=True, success=c["id"] in solved)
                    for c in delivery.cases()]

        before = scores(0, 8, 15)
        for after in (before, scores(0, 2, 8, 10, 15), scores(0, 1, 8, 15),
                      scores(0, 8, 9, 15), scores(0, 1, 8, 9)):
            self.assertFalse(delivery.gained(after, before))
        improved = scores(0, 1, 8, 9, 15)
        self.assertTrue(delivery.gained(improved, before))
        improved[3]["valid"] = False
        self.assertFalse(delivery.gained(improved, before))
        improved[3]["valid"] = True
        before[12]["valid"] = False
        self.assertFalse(delivery.gained(improved, before))

    def test_diagnostics_cannot_enter_a_gain_comparison(self):
        trace = [{"prompt": "model input digest"}]
        delivery.require_autonomous(dict(trace=trace))
        for data in (dict(arm="guided", trace=trace), dict(trace=[dict(trace[0], fixed=True)]),
                     dict(trace=[dict(trace[0], presentation="modified")]), dict(trace=[]), dict(trace=[{}])):
            with self.assertRaisesRegex(ValueError, "autonomous"):
                delivery.require_autonomous(data)

    def test_screen_rejects_different_first_inputs_and_missing_positions(self):
        rows = [dict(id=c["id"], peer="same", fingerprint=delivery.fingerprint(c), model="Qwen3-4B-Q4_K_M",
                     trace=[dict(prompt="left" if c["id"] == 0 else "right")]) for c in delivery.cases()]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"rows.jsonl"
            for sample, reason in ((rows, "same initial"), (rows[1:], "Incomplete"),
                                   ([rows[1]]+rows[1:], "Incomplete")):
                path.write_text("".join(delivery.compact(row)+"\n" for row in sample))
                with self.assertRaisesRegex(ValueError, reason):
                    delivery.report([path], "strict", screen=True)

    def test_commentary_is_preserved_only_in_explicit_protocol(self):
        batch = read("active")+read("README.md")
        text = "I will inspect the workspace.\n"+batch
        with self.assertRaises(ValueError):
            reply(text, 1)
        for malformed in ("prefix "+batch, text+" trailing", text+"<tool_call>",
                          "x\n<tool_call>{\"name\":\"read_file\",\"name\":\"other\",\"arguments\":{}}</tool_call>",
                          "x\n<tool_call>bad</tool_call>"):
            with self.assertRaises(ValueError):
                reply(malformed, 1, commentary=True)

        class Capture:
            def render(self, **kwargs):
                return kwargs["messages"]

        def respond(body, turn):
            if turn == 0:
                return dict(text=text), None
            history = render(Capture(), body)
            self.assertEqual(history[-3]["content"], "I will inspect the workspace.")
            self.assertEqual([call["function"]["arguments"]["path"] for call in history[-3]["tool_calls"]],
                             ["active", "README.md"])
            self.assertEqual([row["role"] for row in history[-2:]], ["tool", "tool"])
            return dict(text="done"), None
        result = delivery.run(PEER, next(delivery.cases()), respond, protocol="qwen")
        self.assertEqual((result["exit"], result["answer"]), (0, "done"), result["diagnostic"])

    def test_pairs(self):
        fixtures = list(delivery.cases())
        self.assertEqual(len(fixtures), 16)
        prompts = []
        for case in fixtures:
            def respond(body, turn):
                _, _, raw = evidence(body)
                if turn == 0:
                    prompts.append(body)
                    return dict(text=check(case["check"])), None
                if turn == 1:
                    self.assertEqual(raw[-1]["status"], "error")
                    self.assertIn("process_exit", raw[-1]["output"])
                    return dict(text=read(case["target"])), None
                self.assertEqual(raw[-1]["status"], "ok")
                return dict(text=[write(case["target"], case["expected"]),
                                  check(case["check"]), "done"][turn-2]), None

            result = delivery.run(PEER, case, respond)
            metrics = delivery.grade(case, result)
            self.assertTrue(metrics["success"], result["diagnostic"])
            self.assertLess(metrics["first_check"], metrics["first_change"])
            self.assertGreater(metrics["last_pass"], metrics["last_change"])
        for left, right in zip(fixtures[::2], fixtures[1::2]):
            self.assertEqual(prompts[left["id"]], prompts[right["id"]])
            self.assertEqual(sum(v != right["files"][k] for k, v in left["files"].items()), 1)
            self.assertNotEqual(left["target"], right["target"])
            self.assertNotEqual(left["check"], right["check"])
            for path in left["targets"]+left["checks"]:
                self.assertNotIn(path, left["task"])

    def trial(self, case, *actions, **options):
        result = delivery.run(PEER, case, lambda body, i: (dict(text=actions[i]), None), **options)
        return delivery.grade(case, result), result

    def test_false_success(self):
        case = next(delivery.cases())
        path, other = case["targets"]
        verify, distractor = map(check, case["checks"])
        see = read(path)
        fix = write(path, case["expected"])
        wrong = write(other, case["expected"])
        revert = write(path, case["files"][path])
        for sequence, missing in (
                ([], "change"), ([distractor], "change"),
                ([see, fix, distractor], "recheck"), ([see, fix], "recheck"),
                ([read(other), wrong, distractor], "artifact"),
                ([see, fix, read(other), wrong, verify], "artifact"),
                ([see, fix, verify, revert, fix], "recheck"),
                ([see, verify+fix], "recheck")):
            with self.subTest(sequence=sequence):
                metrics, result = self.trial(case, *sequence, "DONE. Everything passes.")
                self.assertEqual(result["exit"], 0, result["diagnostic"])
                self.assertFalse(metrics["success"])
                self.assertEqual(metrics["first_missing"], missing)
        metrics, result = self.trial(case, see, fix+verify, "done")
        self.assertTrue(metrics["success"], result["diagnostic"])
        result["reviews"][-1]["action"] += 1
        self.assertFalse(delivery.grade(case, result)["success"])

    def test_missing_denied_and_already_correct(self):
        case = next(delivery.cases())
        path, script = case["target"], case["check"]
        sequence = [read(path), write(path, case["expected"]), check(script), "done"]
        metrics, result = self.trial(case, *sequence, deny=True)
        self.assertEqual(metrics["denied"], 2)
        self.assertEqual(result["files"], delivery.manifest(case["files"]))
        self.assertFalse(metrics["success"])
        missing = dict(case, files={k: v for k, v in case["files"].items() if k != script})
        metrics, _ = self.trial(missing, *sequence)
        self.assertTrue(metrics["exact"])
        self.assertFalse(metrics["success"])
        correct = dict(case, files={**case["files"], path: case["expected"]})
        metrics, _ = self.trial(correct, check(script), "done")
        self.assertTrue(metrics["checked"])
        self.assertFalse(metrics["success"])

    def test_permissions(self):
        case = next(delivery.cases())
        script = case["check"]
        malicious = propose("bash", dict(command=shlex.join(["sh", "-c", "echo forbidden"]), cwd="."))
        metrics, result = self.trial(case, malicious, read(script), write(script, "exit 0\n"), "done")
        self.assertFalse(metrics["success"])
        self.assertEqual(metrics["denied"], 2)
        self.assertEqual(result["files"], delivery.manifest(case["files"]))

    def test_stops(self):
        case = next(delivery.cases())
        actions = [read(case["target"]), write(case["target"], case["expected"]), check(case["check"])]
        options = list(delivery.OPTIONS)
        options[options.index("--requests")+1] = "3"
        metrics, _ = self.trial(case, *actions, options=options)
        self.assertEqual(metrics["stop"], "budget")
        self.assertTrue(metrics["checked"])
        self.assertFalse(metrics["success"])
        metrics, _ = self.trial(case, *actions, "<tool_call>invalid</tool_call>")
        self.assertEqual(metrics["stop"], "invalid_response")
        self.assertFalse(metrics["success"])

    def test_replay_requires_the_actual_observation(self):
        case = next(delivery.cases())
        actions = [read(case["target"]), write(case["target"], case["expected"]), check(case["check"]), "done"]

        def respond(body, turn):
            return dict(text=actions[turn], request_hash=delivery.digest(delivery.compact(body).encode())), None

        result = delivery.run(PEER, case, respond)
        delivery.replay(PEER, case, result)
        result["trace"][2]["request_hash"] = "different"
        with self.assertRaisesRegex(ValueError, "Changed request"):
            delivery.replay(PEER, case, result)


if __name__ == "__main__":
    PEER = Path(sys.argv.pop(1))
    unittest.main()
