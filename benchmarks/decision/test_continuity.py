"""Offline Chat interruptions after an approved, independently countable change."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from chat_budget import chat_line, history
from paired import compact
from repository import propose
from terminal import interact

BASELINE = False
GOAL = "Append ready to data once, then check the project and repair any remaining mismatch."
APPEND = dict(cwd=".", command="printf x >> count && echo ready >> data && echo appended")
CHECK = dict(cwd=".", command="sh check.sh")
OLD = "user line\n"
NEW = OLD + "ready\n"
CHAT_CAP = 262144


def read(path):
    return propose("read_file", dict(path=path, offset=0, length=256))


def fix(path):
    return dict(path=path, edits=[dict(old_text="pending", new_text="ready")])


def private_call(action, turn, padding):
    packet = json.loads(chat_line(action, turn + 1))
    message = packet["choices"][0]["message"]
    message.update(reasoning_content="PRIVATE_THOUGHT" + "x" * padding, encrypted_content="PRIVATE_BLOCK")
    message["tool_calls"][0]["id"] = "PRIVATE_CALL"
    return dict(completion=packet)


class Continuity(unittest.TestCase):
    def project(self, assertion="A", needs_fix=False):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name).resolve()
        self.work, self.store = folder/"project", folder/"store"
        self.work.mkdir()
        self.store.mkdir(mode=0o700)
        # Report the assertion as data. A nonzero command exit is a distinct
        # durable pending effect and must block repairs until reconciled.
        check = ('test "$(tail -n 1 data)" = ready || exit 1\n'
                 f'test "$(cat {assertion})" = ready && echo PASS || echo "needs {assertion}"\n')
        state = "pending\n" if needs_fix else "ready\n"
        self.initial = {"data": OLD, "A": state, "B": state, "check.sh": check}
        for path, text in self.initial.items():
            (self.work/path).write_text(text)

    def session(self, fault=None, handoff=False, pending=False, deny=False, requests=8, driver=interact):
        append = dict(APPEND, command=APPEND["command"] + ("; exit 7" if pending else ""))

        def approve(review):
            name, args = review["name"], review["args"]
            if name == "bash":
                self.assertIn(args, (append, CHECK))
                return not deny
            self.assertEqual(name, "apply_edits")
            self.assertIn(args, (fix("A"), fix("B")))
            return True

        def respond(body, turn):
            self.assertNotIn("!fault", str(body))
            task = json.loads(body["messages"][1]["content"])
            self.assertEqual(task["task"], GOAL)
            if not turn:
                if handoff:
                    rows = task["handoff"]
                    self.assertEqual((rows[0]["run"], rows[0]["original_goal"]), (1, GOAL))
                    effect, = [row for row in rows if row.get("operation") == "effect"]
                    self.assertEqual((effect["request"], effect["observed"], effect["unresolved"]), (4, 1, int(pending)))
                    proposal, = [row for row in rows if row["kind"] == "proposal"]
                    self.assertEqual(json.loads(proposal["body"]), append)
                    observation, = [row for row in rows if row["kind"] == "observation"]
                    self.assertEqual((observation["published"], observation["request"]), (1, 4))
                    self.assertEqual(observation["status"], "error" if pending else "ok")
                    self.assertEqual(json.loads(observation["body"])["stdout"], "appended\n")
                    self.assertEqual((rows[-1]["kind"], rows[-1]["request"]), ("decision", 5))
                return dict(text=read("data")), None
            _, raw, native = history(body)
            last = (raw + native)[-1]
            if last["status"] == "denied":
                return dict(text="denied"), None
            report = json.loads(last["output"])
            if fault and ((not handoff and report.get("stdout") == "appended\n") or handoff):
                return ({}, "eof") if fault == "eof" else (dict(transport=fault), None)
            if "content" in report:
                if report["path"] != "data":
                    self.assertEqual(report["content"], "pending\n")
                    action = propose("apply_edits", fix(report["path"]))
                elif not handoff and report["content"] == OLD:
                    action = propose("bash", append)
                elif report["content"] == NEW:
                    # Deliberately propose replay in the unresolved-effect control.
                    action = propose("bash", append if pending else CHECK)
                else:
                    action = "version conflict"
            elif report.get("applied"):
                action = propose("bash", CHECK)
            elif report.get("stdout") == "appended\n":
                action = read("data")
            else:
                self.assertEqual(report["exit_code"], 0)
                output = report["stdout"].strip()
                self.assertIn(output, ("PASS", "needs A", "needs B"))
                action = "checked" if output == "PASS" else read(output[-1])
            return dict(text=action), None

        args = [PEER, "run", "--provider", "deepseek", "--model", "local", "--reasoning-effort", "high",
                "--workspace", self.work, "--allow-read", "--allow-write", "--allow-exec", "--activity",
                "--max-tokens", "8192", "--steps", "26", "--requests", str(requests)]
        if self.store:
            args.extend(["--store", self.store])
        if handoff:
            args.extend(["--handoff", "1"])
        result = driver(args + ["--", GOAL], respond, approve, chat=True)
        self.assertEqual(result["error"], "eof" if fault == "eof" else None)
        self.assertNotIn("!fault", result["answer"] + result["diagnostic"])
        if self.store:
            self.assertIn("store_run=2 parent=1" if handoff else "store_run=1 parent=0", result["diagnostic"])
        if not deny:
            self.assertEqual((self.work/"count").read_bytes(), b"x")
        return result

    def interrupt(self, fault, stage, status="unknown", review=False, pending=False):
        result = self.session(fault, pending=pending)
        self.assertEqual((result["exit"], len(result["trace"]), len(result["reviews"])), (1, 3, 1))
        self.assertEqual((self.work/"data").read_text(), NEW)
        log = result["diagnostic"]
        self.assertIn(f"task_granted=8 charged=3 reserved=0 remaining=5 known_http={2 if fault == 'unsent' else 3}", log)
        if BASELINE:
            self.assertIn("Chat transport failed", result["answer"])
            self.assertNotIn("model_interruption", log)
            self.assertNotIn("--handoff", log)
            return
        http = "not_sent" if fault == "unsent" else "attempted"
        self.assertIn(f"model_interruption run=1 request=5 dispatch=3 stage={stage} http={http} status={status} "
                      f"usage=unknown decision=failure actions=none next={'review' if review else 'stop'}", log)
        self.assertEqual("--handoff 1" in log, review)

    def rebuild(self, result, repair=None):
        self.assertEqual((result["exit"], result["answer"]), (0, "checked"), result["diagnostic"])
        self.assertEqual(result["reviews"][-1]["args"], CHECK)
        actual = {p.name: p.read_bytes() for p in self.work.iterdir()}
        expected = dict(self.initial, data=NEW, count="x")
        if repair:
            expected[repair] = "ready\n"
        self.assertEqual(actual, {k: v.encode() for k, v in expected.items()})
        with tempfile.TemporaryDirectory() as tmp:
            for path, text in self.initial.items():
                (Path(tmp)/path).write_text(text)
            for path, data in actual.items():
                if path not in self.initial or data != self.initial[path].encode():
                    (Path(tmp)/path).write_bytes(data)
            out = subprocess.check_output(["sh", "check.sh"], cwd=tmp, timeout=5)
            self.assertEqual(out, b"PASS\n")

    def test_peer_eof(self):
        self.project()
        self.interrupt("eof", "transport")

    def test_normal_and_request_boundary(self):
        for limit in (5, 4):
            with self.subTest(limit=limit):
                self.project()
                result = self.session(requests=limit)
                self.assertEqual(len(result["trace"]), limit)
                self.assertNotIn("model_interruption", result["diagnostic"])
                if limit == 5:
                    self.rebuild(result)
                else:
                    self.assertEqual(result["exit"], 1)

    def test_explicit_handoff(self):
        for fault, repair in (("unsent", None), ("500", None), ("500", "A"), ("500", "B")):
            with self.subTest(fault=fault, repair=repair):
                self.project(repair or "A", bool(repair))
                if fault == "unsent":
                    self.interrupt(fault, "unsent", review=True)
                else:
                    self.interrupt(fault, "http", "500", review=True)
                result = self.session(handoff=True, requests=6)
                calls = 6 if repair else 3
                self.assertEqual(len(result["trace"]), calls)
                self.assertIn(f"task_granted=14 charged={3+calls} reserved=0 remaining={11-calls} "
                              f"known_http={3+calls-(fault == 'unsent')}", result["diagnostic"])
                self.assertEqual([r["args"] for r in result["reviews"]],
                                 [CHECK, fix(repair), CHECK] if repair else [CHECK])
                self.rebuild(result, repair)

    def test_stop(self):
        for fault, stage, code in (("timeout", "timeout", "unknown"), ("incomplete", "incomplete", "unknown"),
                                   ("incomplete_500", "incomplete", "500"),
                                   ("cancelled", "cancelled", "unknown"), ("malformed", "protocol", "200"),
                                   ("401", "http", "401"), ("403", "http", "403")):
            with self.subTest(fault=fault):
                self.project()
                self.interrupt(fault, stage, code)

    def test_no_store(self):
        self.project()
        self.store = None
        result = self.session("500")
        self.assertEqual((result["exit"], len(result["trace"])), (1, 3))
        self.assertIn("model_interruption run=0 request=5 dispatch=3 stage=http http=attempted status=500 "
                      "usage=unknown decision=failure actions=none next=stop", result["diagnostic"])
        self.assertIn("No saved Run", result["diagnostic"])
        self.assertNotIn("--handoff", result["diagnostic"])

    def test_preflight_does_not_inherit_a_previous_200(self):
        self.project()
        (self.work/"wide").write_text('"' * 4096)
        batch = propose("read_file", dict(path="wide", offset=0, length=4096)) * 8
        args = [PEER, "run", "--provider", "deepseek", "--model", "local",
                "--workspace", self.work, "--store", self.store, "--max-tokens", "8192",
                "--allow-read", "--steps", "70", "--requests", "10", "--memory", "keep", "--", GOAL]
        result = interact(args, lambda *_: (dict(text=batch), None), lambda _: False, chat=True)
        self.assertEqual(result["exit"], 1)
        self.assertTrue(result["trace"])
        self.assertIn("main_last_http_status=200", result["diagnostic"])
        self.assertIn("stage=request_capacity http=not_sent status=unknown usage=unknown "
                      "decision=failure actions=none next=stop", result["diagnostic"])
        self.assertNotIn("--handoff", result["diagnostic"])

    def test_capacity_rebuild_after_approval(self):
        def exercise(padding):
            self.project()

            def driver(args, respond, approve, **options):
                def peer(body, turn):
                    step, error = respond(body, turn)
                    if turn == 2:
                        step = private_call(step["text"], turn, padding)
                    wire = compact(body).encode()
                    projected, raw, native = history(body)
                    tools = {t["function"]["name"] for t in body["tools"]}
                    self.assertEqual("read_evidence" in tools, bool(projected))
                    if projected:
                        self.assertNotIn(b"PRIVATE_", wire)
                        self.assertEqual(len(raw), 2)
                        self.assertEqual(json.loads(projected[0]["derived_summary"])["kind"], "mu_decision")
                    elif turn >= 3:
                        self.assertIn(b"PRIVATE_THOUGHT", wire)
                    step.update(size=len(wire), observations=(len(raw), len(native)))
                    return step, error

                return interact(args[:2] + ["--memory", "capacity"] + args[2:], peer, approve, **options)

            result = self.session(requests=5, driver=driver)
            self.rebuild(result)
            self.assertEqual([r["args"] for r in result["reviews"]], [APPEND, CHECK])
            self.assertIn("charged=5 reserved=0 remaining=0 known_http=5", result["diagnostic"])
            self.assertNotIn("PRIVATE_", result["diagnostic"] + result["answer"])
            self.assertEqual(len(result["trace"]), 5)
            return result["trace"]

        # Calibrate the complete native request, including tools and escaping.
        # At the exact limit the check still appends. Its result forces a rebuild.
        # One extra private byte moves the rebuild earlier by exactly one request.
        baseline = exercise(0)
        self.assertEqual(baseline[4]["observations"], (0, 4))
        padding = CHAT_CAP - baseline[3]["size"]
        exact = exercise(padding)
        self.assertEqual(exact[3]["size"], CHAT_CAP)
        self.assertEqual([s["observations"] for s in exact[3:]], [(0, 3), (2, 0)])
        over = exercise(padding + 1)
        self.assertEqual([s["observations"] for s in over[3:]], [(2, 0), (2, 1)])

    def test_capacity_preserves_only_group(self):
        self.project()

        def respond(body, turn):
            self.assertEqual(turn, 0)
            # The private response fits the native history excluding tool schemas.
            # Reattaching those schemas and the observation exceeds the next request.
            return private_call(read("data"), turn, CHAT_CAP - len(compact(body).encode())), None

        args = [PEER, "run", "--provider", "deepseek", "--model", "local", "--workspace", self.work,
                "--allow-read", "--requests", "2", "--max-tokens", "8192",
                "--memory", "capacity", "--memory-keep-groups", "1", "--", GOAL]
        result = interact(args, respond, lambda _: False, chat=True)
        self.assertEqual((result["exit"], len(result["trace"]), result["reviews"]), (1, 1, []))
        self.assertIn("stage=request_capacity http=not_sent", result["diagnostic"])
        self.assertIn("generation=0 main_dispatches=2 summary_dispatches=0", result["diagnostic"])
        self.assertNotIn("PRIVATE_", result["diagnostic"] + result["answer"])

    def test_capacity_checks_the_rebuilt_request(self):
        self.project()
        (self.work/"wide").write_text('"' * 4096)
        batch = propose("read_file", dict(path="wide", offset=0, length=4096)) * 8

        def respond(body, turn):
            if not turn:
                return dict(text=read("data")), None
            if turn < 3:
                return dict(text=batch), None
            projected, raw, native = history(body)
            self.assertEqual((len(projected), len(raw), len(native)), (1, 8, 0))
            self.assertTrue(all(r["status"] == "ok" for r in raw))
            return dict(text="received"), None

        # Both runs exceed the limit at the same point. One retained batch
        # fits, two do not. Never silently cut again or publish a failed view.
        for keep in (1, 2):
            args = [PEER, "run", "--provider", "deepseek", "--model", "local", "--workspace", self.work,
                    "--allow-read", "--steps", "48", "--requests", "4", "--max-tokens", "8192",
                    "--memory", "capacity", "--memory-keep-groups", str(keep), "--", GOAL]
            result = interact(args, respond, lambda _: False, chat=True)
            self.assertIsNone(result["error"])
            self.assertIn("main_dispatches=4 summary_dispatches=0", result["diagnostic"])
            if keep == 1:
                self.assertEqual((result["exit"], len(result["trace"]), result["answer"]), (0, 4, "received"))
                self.assertIn("generation=1", result["diagnostic"])
            else:
                self.assertEqual((result["exit"], len(result["trace"])), (1, 3))
                self.assertIn("generation=0", result["diagnostic"])
                self.assertIn("stage=request_capacity http=not_sent", result["diagnostic"])

    def test_capacity_retains_rejection(self):
        for allow in (False, True):
            self.project()
            # A already contains "ready", so even an approved edit cannot match.
            def respond(body, turn):
                if turn == 0:
                    return dict(text=read("A")), None
                if turn == 1:
                    self.assertEqual(json.loads(history(body)[2][-1]["output"])["content"], "ready\n")
                    return private_call(propose("apply_edits", fix("A")), turn,
                                        CHAT_CAP - len(compact(body).encode())), None
                projected, raw, native = history(body)
                self.assertEqual((len(projected), len(raw), len(native)), (1, 1, 0))
                self.assertEqual(raw[0]["status"], "error" if allow else "denied")
                if allow:
                    self.assertEqual(json.loads(raw[0]["output"])["error"], "no_match")
                return dict(text=raw[0]["status"]), None

            args = [PEER, "run", "--provider", "deepseek", "--model", "local", "--workspace", self.work,
                    "--store", self.store, "--allow-read", "--allow-write", "--requests", "3", "--max-tokens", "8192",
                    "--memory", "capacity", "--memory-keep-groups", "1", "--", GOAL]
            result = interact(args, respond, lambda _: allow, chat=True)
            self.assertEqual((result["exit"], len(result["trace"])), (0, 3), result["diagnostic"])
            self.assertEqual([r["args"] for r in result["reviews"]], [fix("A")])
            self.assertEqual((self.work/"A").read_text(), "ready\n")

    def test_handoff_size_and_current_rules(self):
        # The same quoted data fits in a Chat response. Four observations
        # fit the public attachment, eight exceed it after JSON encoding.
        for count in (4, 8):
            with self.subTest(count=count):
                self.project()
                (self.work/"wide").write_text('"' * 4096)
                batch = propose("read_file", dict(path="wide", offset=0, length=4096)) * count
                args = [PEER, "run", "--provider", "deepseek", "--model", "local",
                        "--workspace", self.work, "--store", self.store, "--max-tokens", "8192",
                        "--allow-read", "--steps", "20", "--requests", "4", "--memory", "keep"]
                first = interact(args + ["--", "task" * 3400],
                                 lambda _, turn: (dict(transport="500") if turn else dict(text=batch), None),
                                 lambda _: False, chat=True)
                self.assertIn("status=500 usage=unknown decision=failure actions=none next=review",
                              first["diagnostic"])
                (self.work/"AGENTS.md").write_text("New scope. Read only.\n")

                def verify(body, turn):
                    self.assertEqual((count, turn), (4, 0))
                    task = json.loads(body["messages"][1]["content"])
                    self.assertEqual(task["workspace_rules"]["content"], "New scope. Read only.\n")
                    self.assertEqual(sum(r["kind"] == "observation" for r in task["handoff"]), 4)
                    return dict(text="inspected"), None

                second = interact(args + ["--handoff", "1", "--", GOAL], verify, lambda _: False, chat=True)
                if count == 4:
                    self.assertEqual((second["exit"], second["answer"]), (0, "inspected"))
                else:
                    self.assertEqual((second["exit"], second["trace"], second["reviews"]), (1, [], []))
                    self.assertIn("Handoff exceeds 98304 bytes", second["diagnostic"])
                    self.assertIn("model_http_attempts=0", second["diagnostic"])

    def test_second_failure_stops(self):
        self.project()
        self.interrupt("500", "http", "500", review=True)
        result = self.session("500", handoff=True, requests=6)
        self.assertEqual((result["exit"], len(result["trace"]), result["reviews"]), (1, 2, []))
        self.assertIn("model_interruption run=2 request=3 dispatch=2 stage=http http=attempted status=500 "
                      "usage=unknown decision=failure actions=none next=stop", result["diagnostic"])
        self.assertNotIn("--handoff", result["diagnostic"])

    def test_drift_and_denial(self):
        self.project()
        self.interrupt("unsent", "unsent", review=True)
        (self.work/"data").write_text(NEW + "new user edit\n")
        result = self.session(handoff=True)
        self.assertEqual((result["answer"], result["reviews"]), ("version conflict", []))
        self.assertEqual((self.work/"data").read_text(), NEW + "new user edit\n")
        self.project()
        result = self.session(deny=True)
        self.assertEqual((result["answer"], len(result["trace"])), ("denied", 3))
        self.assertFalse((self.work/"count").exists())
        self.assertEqual((self.work/"data").read_text(), OLD)

    def test_unresolved_effect_blocks_new_approval(self):
        self.project()
        self.interrupt("500", "http", "500", pending=True)
        result = self.session(handoff=True, pending=True)
        self.assertEqual(result["exit"], 1)
        review, = result["reviews"]
        self.assertEqual((review["allowed"], review["args"]["command"]), (True, APPEND["command"] + "; exit 7"))
        self.assertIn("unresolved_effect run=1 request=4 state=published_error blocked_request=4", result["diagnostic"])
        self.assertEqual((self.work/"data").read_text(), NEW)


if __name__ == "__main__":
    PEER = Path(sys.argv.pop(1)).resolve()
    BASELINE = "--baseline" in sys.argv
    if BASELINE:
        sys.argv.remove("--baseline")
    unittest.main(defaultTest="Continuity.test_peer_eof" if BASELINE else None)
