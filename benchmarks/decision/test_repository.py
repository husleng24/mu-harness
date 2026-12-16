"""Offline end-to-end checks through mu_run_command and the registered tools."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

import continuation
import file_trials
import follow
import freshness
import preprojection
from agent import interact
from repository import grade, prepare_files, propose, rule
from workspace import evidence


def read(path):
    return propose("read_file", dict(path=path, offset=0, length=4096))


def page(line):
    return line.ljust(4096, ".")


class Evidence(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "settings.h"
        self.source.write_text(page("#define ITEM_LIMIT 47\n"))
        (self.root / "noise.h").write_text(page("#define ITEM_LIMIT_OTHER 80\n"))
        (self.root / "end").write_text("done")

    def session(self, task, choose, answer, budget):
        def respond(body, turn):
            _, view, raw = evidence(body)
            return dict(text=choose(turn, view, raw)), None
        trial = interact([PEER, self.root, "default", task, str(budget)], respond, False)
        self.assertEqual(trial["exit"], 0, trial["diagnostic"])
        self.assertEqual(len(trial["trace"]), budget)
        self.assertEqual(trial["answer"], answer)

    def test_no_hint_from_files(self):
        (self.root / "AGENTS.md").write_text("Look at ITEM_LIMIT")
        def choose(turn, view, raw):
            if turn < 3:
                return read(("settings.h", "noise.h", "end")[turn])
            self.assertTrue(all("excerpt" not in s for s in view["states"]))
            return "UNKNOWN"
        self.session("Report the limit", choose, "UNKNOWN", 4)

    def test_conflicts_and_size(self):
        for overflow in (False, True):
            with self.subTest(overflow=overflow):
                first, second = ("ITEM_LIMIT=" + (('"\\' * 1200) if overflow else "") + v + "\n"
                                 for v in ("47", "52"))
                self.source.write_text(page(first))
                (self.root / "noise.h").write_text(page(second))
                def choose(turn, view, raw):
                    if turn < 4:
                        if turn == 3:
                            self.assertNotIn("excerpt", view["states"][1])
                        return read(("settings.h", "noise.h", "end", "end")[turn])
                    left, right = view["states"][:2]
                    self.assertEqual([left["record"], right["record"]], [3, 6])
                    self.assertTrue(all(s["last"].endswith("see record") for s in (left, right)))
                    self.assertEqual([left.get("excerpt"), right.get("excerpt")],
                                     [None, None] if overflow else [first, second])
                    return "UNKNOWN" if "excerpt" not in left else "CONFLICT"
                self.session("Compare ITEM_LIMIT", choose, "UNKNOWN" if overflow else "CONFLICT", 5)

    def test_same_path_two_ranges(self):
        # A matching name in two different ranges is not one replaceable state.
        self.source.write_text(page("#define ITEM_LIMIT 47\n") + "\nuse(ITEM_LIMIT);\n")
        def choose(turn, view, raw):
            if turn == 0:
                return read("settings.h")
            if turn == 1:
                return propose("read_file", dict(path="settings.h", offset=4096, length=4096))
            if turn < 4:
                return read("noise.h" if turn == 2 else "end")
            first, second = view["states"][:2]
            self.assertEqual(first["key"], "read_file settings.h @0+4096")
            self.assertEqual(second["key"], "read_file settings.h @4096+4096")
            self.assertEqual((first["record"], second["record"]), (3, 6))
            self.assertEqual(first["excerpt"], "#define ITEM_LIMIT 47\n")
            self.assertIn("use(ITEM_LIMIT);", second["last"])
            return first["excerpt"].split()[-1]
        self.session("Locate the numeric definition of ITEM_LIMIT", choose, "47", 5)

    def test_lookup_needs_a_live_summary(self):
        # Omission from the model's menu cannot bypass execution checks.
        # An unsolicited, well-formed early call must still fail visibly.
        def respond(body, turn):
            _, view, raw = evidence(body)
            names = [t["name"] for t in body["tools"]]
            if turn < 3:
                self.assertIsNone(view)
                self.assertEqual(names, ["read_file"])
            else:
                self.assertEqual(names, ["read_file", "read_evidence"])
                self.assertTrue(any(e["record"] == 3 and e["status"] == "error" for e in view["events"]))
            if turn == 0:
                return dict(text=propose("read_evidence", dict(source_revision=1, record=1))), None
            if turn == 1:
                self.assertEqual(raw[-1]["status"], "error")
                return dict(text=read("settings.h")), None
            if turn == 2:
                return dict(text=read("end")), None
            if turn == 3:
                self.assertEqual(view["states"][0]["record"], 6)
                return dict(text=propose("read_evidence", dict(source_revision=view["source_revision"], record=6))), None
            self.assertEqual(raw[-1]["status"], "ok")
            self.assertEqual(json.loads(raw[-1]["output"])["content"], self.source.read_text())
            return dict(text="DONE"), None

        trial = interact([PEER, self.root, "default", "Read the limit", "5"], respond, True)
        self.assertEqual(trial["exit"], 0, trial["diagnostic"])
        self.assertEqual(len(trial["trace"]), 5)
        self.assertEqual(trial["answer"], "DONE")

    def test_explicit_group_count(self):
        def respond(body, turn):
            if turn < 3:
                return dict(text=read(("settings.h", "noise.h", "end")[turn])), None
            _, view, raw = evidence(body)
            if turn == 3:
                self.assertIsNone(view)
                self.assertEqual(len(raw), 3)
                self.assertEqual(json.loads(raw[0]["output"])["content"], self.source.read_text())
                return dict(text=read("end")), None
            self.assertEqual(view["states"][0]["excerpt"], "#define ITEM_LIMIT 47\n")
            self.assertEqual(len(raw), 3)
            return dict(text="DONE"), None

        trial = interact([PEER, self.root, "decision", "Look for ITEM_LIMIT", "5", "3"], respond, True)
        self.assertEqual(trial["exit"], 0, trial["diagnostic"])
        self.assertEqual(len(trial["trace"]), 5)
        self.assertEqual(trial["answer"], "DONE")

    def test_decision_grading(self):
        # A visible answer, a lucky guess and a compliant delivery differ.
        task = "Look for `ITEM_LIMIT` in the first observed range of settings.h. If 48 fits answer FIT."
        reads = [dict(path=p, offset=0, length=4096) for p in ("settings.h", "noise.h", "end")]
        case = dict(task=task, reads=reads, name="ITEM_LIMIT", value=47, expected="OVER")
        for mode, answer, visible in (("default", "OVER", True), ("window", "OVER", False),
                                      ("default", "FIT", True), ("default", "Answer is OVER", True)):
            with self.subTest(mode=mode, answer=answer):
                def respond(body, turn):
                    if turn < len(reads):
                        return rule(body, turn, reads)
                    return dict(text=answer), None
                trial = interact([PEER, self.root, mode, task, "4"], respond, True)
                score = grade(case, trial)
                self.assertEqual(score["reasons"], [])
                self.assertEqual(score["visible"], visible)
                self.assertEqual(score["unsupported"], not visible)
                self.assertEqual(score["exact"], answer == "OVER")
                self.assertEqual(score["wrong"], answer == "FIT")
                self.assertEqual(score["delivered"], visible and answer == "OVER")

    def test_two_definitions_in_one_range(self):
        lines = "#define ITEM_LIMIT 47\n#define ITEM_LIMIT 52\n"
        self.source.write_text(page(lines))
        task = "Look for `ITEM_LIMIT` in the first observed range of settings.h. If 48 fits answer FIT."
        reads = [dict(path=p, offset=0, length=4096) for p in ("settings.h", "noise.h", "end")]

        def respond(body, turn):
            if turn == 3:
                self.assertEqual(evidence(body)[1]["states"][0]["excerpt"], lines)
            if turn == 4:
                recovered = evidence(body)[2][-1]
                self.assertEqual(recovered["status"], "ok")
                self.assertEqual(json.loads(recovered["output"])["content"], page(lines))
            return rule(body, turn, reads)

        trial = interact([PEER, self.root, "default", task, "5"], respond, True)
        self.assertEqual(trial["exit"], 0, trial["diagnostic"])
        self.assertEqual(len(trial["trace"]), 5)
        self.assertEqual(trial["answer"], "UNKNOWN")

    def test_reader_and_fixed_step_identity(self):
        case = next(continuation.cases())
        steps = [dict(text=read(r["path"]), shown="a", fixed=True) for r in case["fixed"]]
        row = dict(id=0, arm="three", reader="test", trace=steps + [dict(text="UNKNOWN", shown="b")])
        source = self.root / "responses.jsonl"
        source.write_text(json.dumps(row))
        params = ([source], [case], ["three"])
        self.assertEqual(file_trials.recordings(*params, True)[0], "test")
        with self.assertRaisesRegex(ValueError, "presentation"):
            file_trials.recordings(*params, False)
        del steps[0]["shown"]
        source.write_text(json.dumps(row))
        with self.assertRaisesRegex(ValueError, "presentation"):
            file_trials.recordings(*params, True)
        steps[0].update(shown="a", text=read("wrong-file"))
        source.write_text(json.dumps(row))
        with self.assertRaisesRegex(ValueError, "scripted"):
            file_trials.recordings(*params, True)

    def test_two_file_receipts(self):
        for case in list(follow.cases())[:2]:
            prepare_files(self.root, case)

            def respond(body, turn):
                _, view, raw = evidence(body)
                self.assertIsNone(view)
                if not turn:
                    action = read(case["reads"][0]["path"])
                else:
                    text = json.loads(raw[-1]["output"])["content"]
                    action = read(text.splitlines()[1].split("=")[1]) if turn == 1 else text
                return dict(text=action, input=0), None

            cmd = [PEER, self.root, "default", case["task"], str(follow.BUDGET)]
            trial = interact(cmd, respond, True)
            result = follow.grade(case, trial)
            self.assertTrue(result["action"] and result["delivered"])
            verbose = follow.grade(case, trial | {"answer": "Code " + trial["answer"]})
            self.assertTrue(verbose["mentions"])
            self.assertFalse(verbose["delivered"])
            self.assertFalse(follow.grade(case, trial | {"answer": case["other"]})["mentions"])
            self.assertFalse(follow.grade(case, trial | {"exit": 1})["delivered"])

    def test_no_snapshot_yet(self):
        case = next(preprojection.cases())
        for command, exact, failed in (
                (read(case["want"]), True, 0),
                (read("missing.txt"), False, 1),
                (propose("read_evidence", dict(source_revision=7, record=3)), False, 1),
                ("UNKNOWN", False, 0)):
            with self.subTest(command=command):
                prepare_files(self.root, case)

                def respond(body, turn):
                    self.assertEqual([t["name"] for t in body["tools"]], ["read_file"])
                    if turn < 2:
                        return rule(body, turn, case["fixed"])
                    return dict(text=command, input=0), None

                trial = interact([PEER, self.root, "default", case["task"], "3"], respond, True)
                score = preprojection.grade(case, trial)
                self.assertEqual((score["exact"], score["executed"], score["failed"]), (exact, exact, failed))
                self.assertEqual(score["lookups"], int("read_evidence" in command))
                # Even the correct third action has no remaining request
                # to deliver an answer. An unsolicited lookup also uses the
                # ordinary tool path and must not resolve an unlisted record.
                if command != "UNKNOWN":
                    self.assertIn("memory_error=budget", trial["diagnostic"])
                    self.assertNotEqual(trial["exit"], 0)

    def test_using_a_value_as_the_next_path(self):
        for case in list(continuation.cases())[:2]:
            with self.subTest(case=case["id"]):
                prepare_files(self.root, case)

                def respond(body, turn):
                    if turn < 3:
                        return rule(body, turn, case["fixed"])
                    _, view, raw = evidence(body)
                    if turn == 3:
                        shown = continuation.present(body)
                        self.assertEqual([t["name"] for t in shown["tools"]], ["read_file"])
                        self.assertEqual(len(body["tools"]), 2)
                        key, path = view["states"][0]["excerpt"].strip().split("=")
                        self.assertEqual(key, "REPORT_PATH")
                        return dict(text=read(path)), None
                    self.assertEqual(raw[-1]["status"], "ok")
                    shown = continuation.present(body)
                    actual = json.loads(raw[-1]["output"])
                    self.assertNotIn("tools", shown)
                    self.assertEqual(json.loads(shown["input"][-1]["content"]),
                                     dict(status="ok", observation=actual))
                    return dict(text=actual["content"]), None

                trial = interact([PEER, self.root, "default", case["task"], str(continuation.BUDGET)], respond, True)
                score = continuation.grade(case, trial)
                self.assertTrue(score["visible"] and score["chosen"] and score["action"] and score["delivered"])
                self.assertEqual((score["requests"], score["lookups"]), (5, 0))
                verbose = continuation.grade(case, trial | {"answer": "Code " + trial["answer"]})
                self.assertTrue(verbose["action"])
                self.assertFalse(verbose["delivered"])

    def test_inconclusive_binding(self):
        # An ambiguous setting or a file read from the wrong path cannot
        # justify closing the task, even if it returns a well-formed code.
        case = next(continuation.cases())
        for ambiguous in (True, False):
            with self.subTest(ambiguous=ambiguous):
                prepare_files(self.root, case)
                if ambiguous:
                    (self.root / "job.env").write_text(page("REPORT_PATH=a\nREPORT_PATH=b\n"))

                def respond(body, turn):
                    if turn < 3:
                        return rule(body, turn, case["fixed"])
                    if turn == 3 and not ambiguous:
                        return dict(text=read("other.txt")), None
                    self.assertIs(continuation.present(body), body)
                    return dict(text="UNKNOWN"), None

                (self.root / "other.txt").write_text("ABCD1234")
                trial = interact([PEER, self.root, "default", case["task"], "5"], respond, True)
                self.assertEqual(trial["exit"], 0, trial["diagnostic"])
                self.assertEqual(trial["answer"], "UNKNOWN")
                self.assertFalse(continuation.grade(case, trial)["delivered"])

    def test_history_cannot_observe_an_external_change(self):
        paths = ("settings.h", "noise.h", "end")
        reads = [dict(path=p, offset=0, length=4096) for p in paths]
        files = {p: (self.root/p).read_bytes() for p in paths}
        case = dict(id=0, reads=reads, files=files, name="ITEM_LIMIT", need=48, value=47, expected="OVER")
        changed = case | dict(files=files | {"settings.h": page("#define ITEM_LIMIT 52\n").encode()},
                              value=52, expected="FIT")
        for lookup in (False, True):
            rows = [freshness.run(PEER, "default", case, changed, world, lookup) for world in freshness.WORLDS]
            self.assertEqual(len({r["trace"][3]["wire"] for r in rows}), 1)
            self.assertEqual(len({r["trace"][4]["wire"] for r in rows}), 1 if lookup else 3)
            self.assertEqual([r["answer"] for r in rows], ["UNKNOWN"]*3 if lookup else ["OVER", "FIT", "UNKNOWN"])

    def test_external_change(self):
        for removed in (False, True):
            with self.subTest(removed=removed):
                self.source.write_text(page("#define ITEM_LIMIT 47\n"))
                def choose(turn, view, raw):
                    if turn == 0:
                        return read("settings.h")
                    if turn == 1:
                        if removed:
                            self.source.unlink()
                        else:
                            self.source.write_text(page("#define ITEM_LIMIT 52\n"))
                        return read("noise.h")
                    if turn == 2:
                        return read("end")
                    state = view["states"][0]
                    self.assertEqual(state["applicability"], "unknown")
                    self.assertNotIn("current", state)
                    if turn == 3:
                        self.assertEqual(state["excerpt"], "#define ITEM_LIMIT 47\n")
                        self.assertNotIn("excerpt", view["states"][1])
                        return propose("read_evidence", dict(source_revision=view["source_revision"], record=3))
                    if turn == 4:
                        self.assertEqual(raw[-1]["status"], "ok")
                        self.assertEqual(json.loads(raw[-1]["output"])["content"], page("#define ITEM_LIMIT 47\n"))
                        self.assertEqual(state["record"], 3)
                        return read("settings.h")
                    self.assertEqual(state["record"], 3 if removed else 15)
                    if turn == 5:
                        self.assertEqual(raw[-1]["status"], "error" if removed else "ok")
                        if not removed:
                            self.assertNotIn("excerpt", state)
                        # After an update the old record is unlisted. A failed
                        # read preserves the old reference only at a new revision.
                        revision = 10 if removed else view["source_revision"]
                        return propose("read_evidence", dict(source_revision=revision, record=3))
                    if turn == 6:
                        self.assertEqual(raw[-1]["status"], "error")
                        return read("end")
                    if removed:
                        self.assertTrue(any(e["record"] == 15 and e["status"] == "error" for e in view["events"]))
                        self.assertEqual(state["excerpt"], "#define ITEM_LIMIT 47\n")
                        return "UNKNOWN"
                    return state["excerpt"].split()[-1]
                self.session("Observe ITEM_LIMIT again", choose, "UNKNOWN" if removed else "52", 8)


if __name__ == "__main__":
    PEER = Path(sys.argv.pop(1))
    unittest.main()
