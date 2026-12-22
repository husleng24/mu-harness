"""Check the two worlds against real Git bytes, project checks and offline scoring."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from evidence_cases import cases, check_script, PROJECTS, snapshot
import evidence_trial as et
from paired import compact
import work_trial


class Fake:
    def __init__(self, case, mode, reply, stop="stop", context=et.CONTEXT):
        self.case, self.mode, self.reply, self.stop, self.context = case, mode, reply, stop, context

    def render(self, *, messages, tools, enable_thinking, add_generation_prompt):
        body = et.request(self.case["task"], self.case["files"])
        if (messages != body["messages"] or tools or not add_generation_prompt
                or enable_thinking != (self.mode == "thinking")):
            raise AssertionError("Changed public inputs")
        suffix = "" if enable_thinking else "<think>\n\n</think>\n\n"
        return "<|im_start|>user\n"+messages[0]["content"]+"<|im_end|>\n<|im_start|>assistant\n"+suffix

    def tokenize(self, data, *, add_bos, special):
        return list(data)

    def n_ctx(self):
        return self.context

    def __call__(self, ids, *, temperature, max_tokens, repeat_penalty):
        count = max_tokens if self.stop != "stop" else len(self.reply)
        return dict(choices=[dict(text=self.reply, finish_reason=self.stop)], usage=dict(completion_tokens=count))


def simulate(case, mode, index, reply, stop="stop"):
    fake = Fake(case, mode, reply, stop)
    start = et.identity(case, "dev", index, mode)
    return start, dict(start, **et.trial(fake, fake, mode, case))


class Decisions(unittest.TestCase):
    def test_identification(self):
        for projects in PROJECTS.values():
            for p in projects:
                missing = snapshot(p, "missing", 0)
                self.assertEqual(missing, snapshot(p, "missing", 1))
                positions = []
                for side in range(2):
                    active = snapshot(p, "current", side)
                    mixed = snapshot(p, "mixed", side)
                    stale = snapshot(p, "stale", 1-side)
                    keep = snapshot(p, "keep", side)
                    self.assertEqual(mixed["expected"], active["expected"])
                    self.assertEqual(active["expected"]["path"], p.paths[side])
                    self.assertEqual(keep["expected"], {"keep": p.paths[side]})
                    self.assertEqual(stale["expected"], missing["expected"])
                    self.assertEqual(missing["expected"], {"read": p.source})
                    for case in (active, mixed, stale):
                        self.assertEqual(case["task"], missing["task"])
                        self.assertEqual({k: v for k, v in case["files"].items() if k != p.source},
                                         missing["files"])
                    rows = mixed["files"][p.source].splitlines(keepends=True)
                    self.assertCountEqual(rows, [active["files"][p.source], stale["files"][p.source]])
                    positions.append(rows.index(active["files"][p.source]))
                self.assertCountEqual(positions, [0, 1])

    def test_actual_files(self):
        for group, projects in PROJECTS.items():
            inputs = set()
            for index, case in enumerate(cases(group)):
                p = projects[index//9]
                body = et.request(case["task"], case["files"])
                public = json.loads(body["messages"][0]["content"].removeprefix(et.REQUEST))
                inputs.add(compact(body))
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    work_trial.initialize(root, case)
                    files = work_trial.git(root, "ls-files").splitlines()
                    self.assertEqual(public, dict(task=case["task"], files={f: (root/f).read_text() for f in files}))
                    self.assertEqual(list(public["files"]), files)

                    def check():
                        result = subprocess.run(["sh", "-c", check_script(p)], cwd=root, capture_output=True, timeout=5)
                        return result.returncode == 0 and result.stdout == b"PASS\n"

                    answer = case["expected"]
                    self.assertEqual(check(), "keep" in answer)
                    if "path" in answer:
                        path, content = answer["path"], answer["content"]
                        other = next(q for q in p.paths if q != path)
                        for name, text in ((other, content), (path, "wrong\n"), (path, content)):
                            (root/name).write_bytes(text.encode())
                            self.assertEqual(check(), name == path and text == content)
                            (root/name).write_bytes(public["files"][name].encode())
            self.assertEqual(len(inputs), 18)

    def test_scoring_and_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for mode in et.MODES:
                for index, case in enumerate(cases("dev")):
                    reply = compact(case["expected"])
                    if mode == "thinking":
                        reply = "<think>PRIVATE</think>\n"+reply
                    start, row = simulate(case, mode, index, reply)
                    self.assertNotIn("PRIVATE", compact(row))
                    self.assertIsNone(et.select(folder))
                    file = et.path(folder, "dev", index, mode)
                    file.write_text(compact(start)+"\n")
                    self.assertEqual(et.summary(folder, "dev", mode)["results"]["interrupted"], 1)
                    self.assertIsNone(et.select(folder))
                    file.write_text(compact(start)+"\n"+compact(row)+"\n")
                self.assertEqual(et.summary(folder, "dev", mode)["results"], {"correct": 18})
            self.assertEqual(et.select(folder), "direct")
            with file.open("a") as stream:
                print(compact(row), file=stream)
            with self.assertRaises(ValueError):
                et.select(folder)

    def test_errors(self):
        case = next(cases("dev"))
        valid = compact(case["expected"])
        for answer in ("", "null", "[]", "```"+valid, '{"path":"","content":0}', '{"read":"a","read":"a"}',
                       '{"read":"a","keep":"b"}', '{"keep":"\\ud800"}', valid+"extra", '{"read":false}'):
            _, bad = simulate(case, "direct", 0, answer)
            self.assertEqual(et.score(bad, case, "dev", 0, "direct"), "format")
        for reply in (valid, "<think>missing", "prefix</think>"+valid, "<think></think></think>"+valid):
            _, bad = simulate(case, "thinking", 0, reply)
            self.assertEqual(et.score(bad, case, "dev", 0, "thinking"), "boundary")
        _, limited = simulate(case, "direct", 0, valid, "length")
        self.assertEqual(et.score(limited, case, "dev", 0, "direct"), "generation_limit")
        _, row = simulate(case, "direct", 0, valid)
        for change in (dict(chosen=[]), dict(prompt="a"*64), dict(output=0), dict(error="format"),
                       dict(input=True), dict(index=False), dict(seconds=float("nan")), dict(output=et.OUTPUT+1)):
            with self.assertRaises(ValueError):
                et.score(dict(row, **change), case, "dev", 0, "direct")
        expected = case["expected"]
        read, keep = dict(read="a"), dict(keep="b")
        for wanted, answer, result in (
            (expected, read, "extra_read"), (expected, keep, "missed_change"), (keep, expected, "extra_change"),
            (read, expected, "unsupported_change"), (read, keep, "unsupported_keep"),
            (read, dict(read="b"), "wrong_source"), (keep, dict(keep="c"), "wrong_keep"),
            (expected, dict(expected, content=expected["content"][:-1]), "wrong_content"),
            (expected, dict(expected, path="./"+expected["path"]), "wrong_target"),
        ):
            self.assertEqual(et.classify(wanted, et.fields(compact(answer))), result)


if __name__ == "__main__":
    unittest.main()
