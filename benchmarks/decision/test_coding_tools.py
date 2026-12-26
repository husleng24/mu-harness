"""Offline controls for coding tools, permissions and independent delivery scoring."""
import json
from pathlib import Path
import shlex
import socket
import sys
import tempfile
import unittest

from chat_budget import history
import coding_trials as trials
from repository import propose
from terminal import interact


def session(root, decide, options=(), approve=lambda _: False, chat=True):
    args = [str(PEER), "run", "--model", "local", "--workspace", str(root), "--allow-read", "--activity",
            "--requests", "24", "--steps", "64",
            "--memory", "checkpoint", "--memory-trigger-groups", "8", "--memory-keep-groups", "2"]
    if chat:
        args += ["--provider", "deepseek", "--max-tokens", "1024", "--reasoning-effort", "low"]
    if "--allow-exec" in options:
        args += ["--command-timeout-ms", "5000"]

    def respond(body, turn):
        return dict(text=decide(body, turn)), None

    return interact(args+list(options)+["--", "Inspect this fixture."], respond, approve, chat=chat)


class CodingTools(unittest.TestCase):
    def test_declarations_follow_permission(self):
        for opts, expected in [
                ([], []), (["--allow-search"], ["find_paths", "search_text"]),
                (["--allow-write"], ["write_file", "apply_edits"]),
                (["--allow-exec"], ["bash", "read_job"]),
                (["--allow-write", "--allow-exec"], ["write_file", "apply_edits", "bash", "read_job"]),
                (["--allow-exec", "--jobs"], ["bash", "read_job", "start_process", "send_job_input", "stop_job"])]:
            for chat in (False, True):
                with self.subTest(opts=opts, chat=chat), tempfile.TemporaryDirectory() as tmp:
                    def inspect(body, _):
                        tools = [t["function"] if chat else t for t in body["tools"]]
                        self.assertEqual([t["name"] for t in tools], ["read_file"]+expected)
                        self.assertEqual(tools[0]["parameters"]["properties"]["length"]["maximum"], 24576)
                        for schema in tools:
                            obj = schema["parameters"]
                            self.assertFalse(obj["additionalProperties"])
                            self.assertEqual(set(obj["required"]), set(obj["properties"]))
                            if schema["name"] == "read_job":
                                position, seek = obj["properties"]["offset"]["anyOf"]
                                self.assertEqual(position, {"type": "integer", "minimum": 0})
                                self.assertEqual(set(seek["required"]), {"from", "find"})
                                self.assertFalse(seek["additionalProperties"])
                            if schema["name"] == "apply_edits":
                                edits = obj["properties"]["edits"]
                                self.assertEqual((edits["minItems"], edits["maxItems"]), (1, 8))
                                self.assertFalse(edits["items"]["additionalProperties"])
                        return "Done"

                    run = session(tmp, inspect, opts, chat=chat)
                    self.assertEqual(run["exit"], 0, run["diagnostic"][-200:])
                    self.assertEqual(len(run["trace"]), 1)

    def test_unauthorized_and_unselected_commands(self):
        for opts, name, payload, expected in [
                (["--allow-write"], "bash", {"command": "touch marker", "cwd": "."}, "denied"),
                ([], "read_job", {"job": "a"*16, "stream": "stderr", "offset": {"from": 0, "find": "F"}, "limit": 1}, "error"),
                (["--allow-exec"], "read_job", {"job": "a"*16, "stream": "stderr", "offset": {"from": 0, "find": "FAIL"}, "limit": 1}, "error"),
                (["--allow-exec"], "run_process", {"argv": ["touch", "marker"], "cwd": "."}, "error"),
                (["--allow-exec"], "start_process", {"argv": ["touch", "marker"], "cwd": ".", "pty": False}, "error"),
                (["--allow-exec"], "bash", {"command": "touch marker", "cwd": "."}, "denied"),
                (["--allow-exec"], "bash", {"command": "touch marker", "cwd": "../"}, "error")]:
            with self.subTest(opts=opts, name=name), tempfile.TemporaryDirectory() as tmp:
                def decide(body, turn):
                    if not turn:
                        return propose(name, payload)
                    self.assertEqual(history(body)[-1][-1]["status"], expected)
                    return "Done"

                run = session(tmp, decide, opts)
                self.assertEqual(run["exit"], 0, run["diagnostic"][-200:])
                self.assertEqual(len(run["trace"]), 2)
                self.assertEqual(len(run["reviews"]), int(name == "bash" and opts == ["--allow-exec"] and expected == "denied"))
                self.assertFalse(Path(tmp, "marker").exists())

    def test_history_pages(self):
        for char in ('X', '"', '\x01', '\n'):
            with self.subTest(char=repr(char)), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp, "dir")
                root.mkdir()
                guide = "r"*16384
                (root/"AGENTS.md").write_text(guide)
                (root/"large").write_text(char*500000)
                offset, revisions = 0, set()

                def decide(body, turn):
                    nonlocal offset
                    projected, raw, native = history(body)
                    if projected:
                        revisions.add(projected[0]["source_revision"])
                    if turn:
                        last = (raw+native)[-1]
                        self.assertEqual(last["status"], "ok")
                        self.assertLessEqual(len(last["output"].encode()), 32768)
                        result = json.loads(last["output"])
                        self.assertEqual(result["offset"], offset)
                        self.assertGreater(result["bytes"], 0)
                        self.assertEqual(result["content"], char*result["bytes"])
                        if turn == 1:
                            self.assertEqual(result["directory_rules"], [dict(source="dir/AGENTS.md", content=guide)])
                        else:
                            self.assertNotIn("directory_rules", result)
                        offset += result["bytes"]
                        self.assertEqual(result["next_offset"], offset)
                    if turn == 18:
                        return "Done"
                    return propose("read_file", dict(path="dir/large", offset=offset, length=24576))

                run = session(tmp, decide)
                self.assertEqual(run["exit"], 0, run["diagnostic"][-240:])
                self.assertEqual(len(run["trace"]), 19)
                self.assertGreaterEqual(len(revisions), 2)

    def test_bash_and_activity(self):
        def decide(body, turn):
            if turn:
                result = json.loads(history(body)[-1][-1]["output"])
                self.assertEqual(result["exit_code"], 17)
                self.assertEqual(result["error"], "process_exit")
            if turn == 2:
                return "Done"
            return propose("bash", dict(command="printf private-fixture >&2; (exit 17) | cat", cwd="."))

        with tempfile.TemporaryDirectory() as tmp:
            run = session(tmp, decide, ["--allow-exec"], lambda r: r["name"] == "bash" and
                          r["args"] == dict(command="printf private-fixture >&2; (exit 17) | cat", cwd="."))
        self.assertEqual(run["exit"], 0)
        self.assertEqual(len(run["reviews"]), 2)
        first, second = run["reviews"]
        log = "\n".join(line for line in run["diagnostic"].splitlines() if line.startswith("activity "))
        self.assertIn(f"prior_same_command={first['request']} ", log)
        self.assertIn(f"last_rerun={second['request']} rerun_exit=17", log)
        self.assertNotIn("private-fixture", log)

    def test_previous_failure_without_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = dict(command="printf x >> calls; cat input >&2; exit 7", cwd=".")
            ids = []

            def query(job):
                return dict(job=job, stream="stderr", offset={"from": 0, "find": "FAIL="}, limit=9)

            def approve(review):
                if review["name"] == "bash":
                    return review["args"] == script and len(ids) < 2
                return review["name"] == "read_job" and review["args"] == query(ids[0])

            def decide(body, turn):
                if turn:
                    receipt = history(body)[-1][-1]
                if turn in (1, 2):
                    result = json.loads(receipt["output"])
                    self.assertEqual((receipt["status"], result["exit_code"]), ("error", 7))
                    self.assertTrue(result["stderr_truncated"])
                    self.assertNotIn("FAIL=", receipt["output"])
                    ids.append(result["log_job"])
                if turn < 2:
                    (root/"input").write_text("."*35000 + ("FAIL=BLUE" if turn else "FAIL=GOLD") + "."*3000)
                    return propose("bash", script)
                if turn == 2:
                    self.assertNotEqual(*ids)
                    (root/"input").unlink()
                    return propose("read_job", query(ids[1]))
                if turn == 3:
                    self.assertEqual(receipt["status"], "denied")
                    self.assertNotIn("FAIL=BLUE", json.dumps(body))
                    return propose("read_job", query(ids[0]))
                self.assertEqual(turn, 4)
                page = json.loads(receipt["output"])
                self.assertEqual((receipt["status"], page["job"], page["exit_code"]), ("ok", ids[0], 7))
                self.assertEqual((page["start"], page["next"], page["end"]), (35000, 35009, 38009))
                self.assertTrue(page["matched"])
                return page["escaped_bytes"]

            run = session(root, decide, ["--allow-exec"], approve)
            self.assertEqual(run["exit"], 0, run["diagnostic"][-300:])
            self.assertEqual([r["allowed"] for r in run["reviews"]], [True, True, False, True])
            self.assertEqual(run["answer"], "FAIL=GOLD")
            self.assertEqual((root/"calls").read_bytes(), b"xx")

    def test_log_without_eof(self):
        # Hold a writer in a queued local datagram. No orphan process or
        # timer is needed to keep the pipe open past the child's clean exit.
        with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as hold:
            hold.bind(str(Path(tmp, "hold")))
            Path(tmp, "emit.py").write_text(
                "import array, os, socket\n"
                "os.write(1, b'.'*2048 + b'FAIL')\n"
                "s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)\n"
                "s.sendmsg([b'H'], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [1]))], 0, 'hold')\n")
            script = dict(command=shlex.join([sys.executable, "-I", "-B", "emit.py"]), cwd=".")
            query = {}

            def approve(review):
                return (review["name"] == "bash" and review["args"] == script or
                        review["name"] == "read_job" and review["args"] == query)

            def decide(body, turn):
                if not turn:
                    return propose("bash", script)
                receipt = history(body)[-1][-1]
                result = json.loads(receipt["output"])
                self.assertEqual((result["exit_code"], result["error"]), (0, "incomplete_output"))
                if turn == 1:
                    hold.close()
                    self.assertEqual(receipt["status"], "error")
                    self.assertTrue(result["output_incomplete"] and result["stdout_truncated"])
                    self.assertNotIn("stdout_tail", result)
                    query.update(job=result["log_job"], stream="stdout", offset={"from": 0, "find": "FAIL"}, limit=4)
                    return propose("read_job", query)
                self.assertEqual((turn, receipt["status"]), (2, "ok"))
                self.assertTrue(result["done"] and result["incomplete"] and result["matched"])
                self.assertEqual((result["retained_from"], result["start"], result["end"]), (0, 2048, 2052))
                return result["escaped_bytes"]

            run = session(tmp, decide, ["--allow-exec"], approve)
            self.assertEqual((run["exit"], run["answer"]), (0, "FAIL"), run["diagnostic"][-300:])
            self.assertEqual([r["allowed"] for r in run["reviews"]], [True, True])

    def test_replacements_and_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "source").write_text("one=0\ntwo=0\n")
            Path(tmp, "reference").write_text("one=1\ntwo=2\n")
            changes = [dict(old_text="two=0", new_text="two=2"), dict(old_text="one=0", new_text="one=1")]

            def decide(body, turn):
                if not turn:
                    return propose("apply_edits", dict(path="source", edits=changes))
                event = history(body)[-1][-1]
                self.assertEqual(event["status"], "ok")
                self.assertEqual(json.loads(event["output"])["check_snapshot"]["verdict"], "pass")
                return "Done"

            run = session(tmp, decide, ["--allow-write", "--check", "source", "reference", "--check-feedback"],
                          lambda r: r["name"] == "apply_edits" and r["args"] == dict(path="source", edits=changes))
            self.assertEqual(run["exit"], 0, run["diagnostic"][-400:])
            self.assertEqual(len(run["reviews"]), 1)
            self.assertEqual(Path(tmp, "source").read_bytes(), Path(tmp, "reference").read_bytes())


class Completion(unittest.TestCase):
    def test_workspaces(self):
        for project in ("theme", "invoice", "long"):
            for side in (0, 1):
                with self.subTest(project=project, side=side):
                    rows = {arm: trials.trial(PEER, project, side, arm) for arm in trials.ARMS}
                    for row in rows.values():
                        self.assertTrue(row["success"], row)
                    grouped = rows["grouped"]
                    self.assertLess(grouped["approvals"], rows["batch"]["approvals"])
                    self.assertEqual(grouped["approvals"], rows["span"]["approvals"])
                    if project != "theme":
                        self.assertLess(grouped["actions"], rows["small"]["actions"])
                        self.assertLess(grouped["requests"], rows["small"]["requests"])
                        self.assertEqual(grouped["requests"], rows["span"]["requests"])
                        self.assertEqual(grouped["actions"], rows["rewrite"]["actions"])
                    if project == "long":
                        self.assertGreaterEqual(grouped["rebuilds"], 2)

    def test_drift(self):
        for side in (0, 1):
            for arm in trials.ARMS:
                with self.subTest(side=side, arm=arm):
                    note = trials.trial(PEER, "theme", side, arm, revise="note")
                    conflict = trials.trial(PEER, "theme", side, arm, revise="conflict")
                    self.assertTrue(note["success"] or note["intact"])
                    self.assertEqual(note["success"], arm in ("grouped", "small", "batch"))
                    self.assertFalse(conflict["success"])
                    self.assertEqual(conflict["intact"], arm != "batch")
                    self.assertEqual(conflict["unmatched"], 0)

    def test_partial_reads(self):
        def client(task, arm, page):
            return trials.solve(task, arm, 9)

        row = trials.trial(PEER, "theme", 0, "grouped", client=client)
        self.assertTrue(row["success"] and row["read_first"], row)
        self.assertGreater(row["rebuilds"], 0)

    def test_negative_controls(self):
        row = trials.trial(PEER, "invoice", 0, "grouped", veto=True)
        self.assertTrue(row["exact"] and row["denied"] == 1 and not row["success"])
        blind = ("no_read", "empty_read", "prefix", "same_batch")
        for fault in ("nothing", "wrong", "half", "no_check", "after_check", "no_commit", *blind):
            def client(task, arm, page):
                if fault == "nothing":
                    return "Done"
                routine = trials.solve(task, arm, page)
                batch = next(routine)
                while True:
                    name, args = batch[0]
                    if (fault in blind and name == "read_file"
                            and args["path"] == "reports/east.css"):
                        # Even a correct blind guess is not an observed file.
                        source = trials.fixture("theme", 0)["files"][args["path"]]
                        if fault == "empty_read":
                            empty, = yield [(name, dict(args, offset=len(source.encode())))]
                            self.assertEqual(empty["bytes"], 0)
                        elif fault == "prefix":
                            first, = yield [(name, dict(args, length=1))]
                            self.assertEqual(first["bytes"], 1)
                        batch = routine.send([dict(path=args["path"], content=source, offset=0, more=False)])
                        if fault == "same_batch":
                            # The read is complete, but the edit was proposed before its result.
                            _, result = yield [(name, args), *batch]
                            batch = routine.send([result])
                        continue
                    if name == "apply_edits":
                        if fault == "wrong":
                            args["path"] = "reports/west.css"
                        if fault == "half":
                            args["edits"].pop()
                    if name == "bash":
                        if fault == "no_check" or (args["command"] == trials.COMMIT and fault == "no_commit"):
                            return "Done"
                        if fault == "after_check" and args["command"] == trials.COMMIT:
                            yield [("apply_edits", dict(path="reports/east.css", edits=[
                                dict(old_text="--other: #fff;", new_text="--other: #eee;")]))]
                    observations = yield batch
                    try:
                        batch = routine.send(observations)
                    except StopIteration as end:
                        return end.value

            with self.subTest(fault=fault):
                result = trials.trial(PEER, "theme", 0, "grouped", client=client)
                self.assertFalse(result["success"], result)
                if fault in ("wrong", "half"):
                    self.assertEqual(result["errors"], 1)
                if fault in blind:
                    self.assertTrue(result["exact"] and result["verified"] and result["delivered"])
                    self.assertFalse(result["read_first"])
                elif fault in ("no_check", "no_commit"):
                    self.assertTrue(result["exact"])
                else:
                    self.assertFalse(result["exact"])


if __name__ == "__main__":
    PEER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
