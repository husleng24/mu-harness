"""Fixed trajectories test the grader. Autonomous decisions never have access to these paths."""
import shlex
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

import route_trial as route
import work_trial as work
from repository import propose
from selection import check, read
from trial_report import first_difference, report
from work_trial import COMMIT


def controls(case):
    paths = list(case["changes"])
    inactive = next(p for p in case["targets"] if p not in case["changes"])
    start = [read("README.md"), read("tariffs"), read("published")]

    def edit(path):
        return propose("apply_edits", dict(path=path, edits=[dict(old_text="rate=10", new_text=case["changes"][path].splitlines()[1])]))

    def overwrite(text):
        return propose("write_file", dict(path=paths[-1], content=text, overwrite=True))

    full = start + [call for path in paths for call in (read(path), edit(path))]
    audit = check("audit.sh")
    yield "correct", [*full, audit], True
    batches = [read(p) + read(q) for p, q in zip(paths[::2], paths[1::2])]
    yield "batch", [*start, audit, *batches, *map(edit, paths), audit], True
    yield "read", start, False
    yield "last_missing", [*full[:-2], audit], False
    wrong = propose("apply_edits", dict(path=inactive, edits=[dict(old_text="rate=10", new_text="rate=16")]))
    yield "inactive", [*full, read(inactive), wrong, audit], False
    yield "unchecked", full, False
    # A repeated identical write is not a change. A rollback and a new
    # write are two real changes, even when the final bytes are identical.
    write = overwrite(case["changes"][paths[-1]])
    yield "idempotent", [*full, audit, write], True
    yield "stale", [*full, audit, overwrite(case["files"][paths[-1]]), write], False
    commit = propose("bash", dict(command=shlex.join(COMMIT), cwd="."))
    yield "commit", [*full, audit, commit], False
    yield "halt", [*full, audit], False


def execute(peer, case, name, schedule):
    def fixed(body, turn):
        # Synthetic counts exercise the report without running inference.
        text = schedule[turn] if turn < len(schedule) else "Done"
        step = dict(text=text, prompt=work.delivery.digest(work.compact(body).encode()), input=50, output=1)
        return step, "generation_limit" if turn == len(schedule) and name == "halt" else None

    return route.trial(peer, case, fixed)


class RouteTrial(unittest.TestCase):
    def test_paired_lengths(self):
        # These are artificial accounting examples, not model results.
        token = "a"*64
        trace = [dict(turn=i+1, prompt=token, body=token, reply=token, input=10, output=1)
                 for i in range(64)]
        self.assertEqual(first_difference(trace, trace, "prompt"), 0)
        self.assertIsNone(first_difference(trace[:-1], trace, "prompt"))

        def example(side, count):
            # Multiple actions may share one turn. Keep the operator and
            # effect logs consistent even at the shortest boundary.
            progress = [dict(turn=1+i//2, request=2+i+i//2, correct=i+1, delta=1)
                        for i in range(route.STATIONS)]
            steps = [dict(turn=e["turn"], request=e["request"], op="apply_edits", status="ok")
                     for e in progress]
            steps.append(dict(turn=count-1, request=route.STATIONS+count-1, op="check", status="ok"))
            return dict(id=side, model=next(iter(work.WEIGHTS.values())), profile="checkpoint", options=[],
                        peer=token, context=32768, output_limit=route.BUDGET.output, trace=trace[:count],
                        inputs=count*10, outputs=count, requests=count, stop="finish", success=True,
                        case=work.delivery.digest(work.compact(route.fixture(side)).encode()),
                        first_correct=2, verified=True, git=True, exact=True, correct=route.STATIONS,
                        steps=steps, progress=progress, denied=0, wrong=0,
                        last_change=progress[-1]["request"], last_pass=steps[-1]["request"],
                        rebuilds=[dict(turn=10, revision=9), dict(turn=17, revision=16)])

        left, right = example(0, 32), example(1, 64)
        result = report([left, right], "route")
        self.assertEqual(result["complete_pairs"], 1)
        self.assertEqual(result["successes_32"], 2)
        self.assertEqual(result["successes_64"], 1)
        self.assertIsNone(result["pairs"][0]["first_prompt"])
        self.assertEqual(report([example(0, 31)], "route")["successes_32"], 0)
        self.assertEqual(report([dict(right, rebuilds=[])], "route")["successes_64"], 0)
        with self.assertRaises(ValueError):
            report([dict(left, rebuilds=left["rebuilds"][::-1])], "route")
        with self.assertRaises(ValueError):
            report([dict(right, last_pass=47)], "route")
        progress = right["progress"]
        for change in (dict(steps=[]), dict(progress=[]), dict(last_pass=10**9),
                       dict(progress=[dict(progress[0], delta=0), *progress[1:]]),
                       dict(progress=[dict(progress[0], turn=2), *progress[1:]]),
                       dict(first_correct=3), dict(success=False), dict(exact="false"),
                       dict(outputs=0, trace=[dict(t, output=0, reply=None) for t in trace])):
            with self.subTest(fields=list(change)), self.assertRaises(ValueError):
                report([dict(right, **change)], "route")

    def test_generation_budget(self):
        model, template = Mock(), Mock()
        template.render.return_value = "input"
        model.tokenize.return_value = [1, 2]
        model.return_value = {"choices": [{"text": "incomplete", "finish_reason": "length"}],
                              "usage": {"completion_tokens": 768}}
        body = {"messages": [], "tools": []}
        model.n_ctx.return_value = 769
        _, error = work.generate(model, template, body, output=route.BUDGET.output)
        self.assertEqual(error, "context_limit")
        model.assert_not_called()
        model.n_ctx.return_value = 770
        step, error = work.generate(model, template, body, output=route.BUDGET.output)
        self.assertEqual(error, "generation_limit")
        self.assertEqual(step["output"], 768)
        self.assertEqual(model.call_args.kwargs["max_tokens"], 768)

    def test_scope(self):
        first, second = route.fixture(0), route.fixture(1)
        self.assertEqual(first["task"], second["task"])
        self.assertEqual(first["targets"], second["targets"])
        self.assertEqual(first["files"].keys(), second["files"].keys())
        self.assertEqual([p for p, text in first["files"].items() if text != second["files"][p]], ["published"])
        self.assertTrue(first["changes"].keys().isdisjoint(second["changes"]))
        self.assertEqual(first["changes"].keys() | second["changes"].keys(), set(first["targets"]))
        for case in (first, second):
            self.assertEqual(len(case["changes"]), 34)

    def test_controls(self):
        for side in (0, 1):
            case = route.fixture(side)
            for name, schedule, expected in controls(case):
                with self.subTest(side=side, control=name):
                    result = execute(PEER, case, name, schedule)
                    self.assertEqual(result["requests"], len(schedule) + 1)
                    self.assertEqual(result["success"], expected)
                    record = dict(result, model=next(iter(work.WEIGHTS.values())), context=32768)
                    self.assertEqual(report([record], "route")["successes"], int(expected))
                    if expected:
                        self.assertEqual(result["correct"], 34)
                        self.assertEqual(result["active_paths_read"], 34)
                        self.assertEqual(result["other_paths_read"], 0)
                        self.assertTrue(result["verified"] and result["git"] and result["exact"])
                    if name == "correct":
                        self.assertEqual(result["requests"], 73)
                        self.assertEqual(len(result["rebuilds"]), 10)
                        self.assertEqual([r["correct"] for r in result["progress"]], list(range(1, 35)))
                    elif name == "batch":
                        self.assertEqual(result["errors"], 1)
                    elif name == "last_missing":
                        self.assertEqual(result["correct"], 33)
                    elif name == "inactive":
                        self.assertEqual(result["wrong"], 1)
                        self.assertFalse(result["exact"])
                    elif name == "unchecked":
                        self.assertTrue(result["exact"])
                        self.assertFalse(result["verified"])
                    elif name == "idempotent":
                        self.assertEqual(len(result["progress"]), 34)
                    elif name == "stale":
                        self.assertLess(result["last_pass"], result["last_change"])
                        self.assertTrue(result["exact"])
                        self.assertEqual(len(result["progress"]), 36)
                    elif name == "commit":
                        self.assertTrue(result["verified"])
                        self.assertEqual(result["denied"], 1)
                    elif name == "halt":
                        self.assertTrue(result["verified"])
                        self.assertEqual(result["stop"], "generation_limit")


if __name__ == "__main__":
    PEER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
