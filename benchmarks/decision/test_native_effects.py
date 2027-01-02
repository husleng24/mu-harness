"""Native Flash regressions with an offline model and real approved effects."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from chat_budget import chat_line, history
from repository import propose
from terminal import interact


def command(script):
    return propose("bash", dict(cwd=".", command=script))


def edit(before, after):
    return propose("apply_edits", dict(path="source", edits=[dict(old_text=before, new_text=after)]))


class NativeEffects(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.work, self.config = root/"work", root/"private"
        self.work.mkdir()
        self.config.mkdir(mode=0o700)
        self.source = self.work/"source"
        self.source.write_bytes(b"pending\n")
        self.args = ["--workspace", self.work, "--allow-read", "--allow-write", "--allow-exec",
                     "--steps", "96", "--activity"]

    def task(self, policy, extra=(), *, resume=False, volatile=False, model="deepseek-flash", approve=lambda review: True):
        args = ["run", "--provider", "deepseek", "--model", model, "--requests", "12"]
        if model == "deepseek-flash":
            args += ["--memory", "native"]
        if resume:
            args += ["--handoff", "1"]
        if not volatile and "--store" not in extra:
            args += ["--store", self.config]
        with patch.dict(os.environ, MU_CONFIG_DIR=str(self.config)):
            result = interact([PEER, *args, *self.args, *extra, "--", "Fix and test source."],
                              policy, approve, chat=True)
        self.assertIsNone(result["error"], result["diagnostic"])
        return result

    @property
    def database(self):
        return self.config/"memory.sqlite3"

    def rows(self, sql):
        with closing(sqlite3.connect(self.database.as_uri()+"?mode=ro", uri=True)) as db:
            return db.execute(sql).fetchall()

    def test_missing_target_is_not_an_uncertain_replacement(self):
        # The first attempt must remain a failed edit. Authorize a different
        # exact edit and verify its contents, both in the same batch and later.
        for mode, stored in (("decision", True), ("capacity", True),
                             ("native", True), ("native", False)):
            for together in (True, False):
                with self.subTest(mode=mode, stored=stored, together=together):
                    self.source.write_bytes(b"pending\n")
                    store = self.config/f"{mode}-{together}"
                    args = [PEER, "run", "--provider", "deepseek", "--model", "deepseek-flash",
                            "--requests", "4", "--max-tokens", "4096", *self.args, "--memory", mode]
                    if stored:
                        store.mkdir(mode=0o700)
                        args.extend(["--store", store])
                    first = propose("apply_edits", dict(path="absent", edits=[
                        dict(old_text="old", new_text="new")]))
                    second = edit("pending", "ready")

                    def respond(body, turn):
                        if not turn:
                            return dict(text=first + (second if together else "")), None
                        _, raw, native = history(body)
                        observed = raw + native
                        failure = json.loads(observed[0]["output"])
                        self.assertEqual((observed[0]["status"], failure["error"], failure["applied"],
                                          failure["cleanup_pending"], failure["cleanup_error"]),
                                         ("error", "target_missing", False, False, "none"))
                        if len(observed) == 1:
                            self.assertFalse(together)
                            return dict(text=second), None
                        self.assertEqual((len(observed), observed[1]["status"]), (2, "ok"))
                        self.assertTrue(json.loads(observed[1]["output"])["applied"])
                        return dict(text="corrected"), None

                    result = interact(args + ["--", "Repair the source."], respond, lambda _: True, chat=True)
                    self.assertEqual((result["exit"], result["answer"]), (0, "corrected"), result["diagnostic"])
                    self.assertIn(f"memory={mode} ", result["diagnostic"])
                    self.assertEqual([r["args"]["path"] for r in result["reviews"]], ["absent", "source"])
                    self.assertEqual(self.source.read_bytes(), b"ready\n")
                    self.assertFalse((self.work/"absent").exists())
                    if stored:
                        uri = (store/"memory.sqlite3").as_uri()+"?mode=ro"
                        with closing(sqlite3.connect(uri, uri=True)) as db:
                            self.assertEqual(db.execute("SELECT kind FROM attempts WHERE request=2").fetchall(),
                                             [("missing",)])
                            self.assertEqual(db.execute("SELECT uncertain FROM task_state").fetchall(), [(0,)])

    def test_second_order_changes_the_action_after_a_passing_example(self):
        # Model a saved step value leaking into the requests override. Only
        # the second invocation distinguishes the bug from the clean case.
        probe = command("sh source requests steps && sh source steps requests")
        expected = "3 7\n3 7\n"
        reset = "requests=3; steps=32"
        script = """requests=10; steps=32
for option do
    case "$option" in
        requests) requests=3 ;;
        steps) steps=7 ;;
    esac
done
echo "$requests $steps"
"""

        def respond(body, turn):
            if not turn:
                packet = json.loads(chat_line(probe, 1))
                if mode == "native":
                    # Leave zero headroom for the next observation.
                    packet["usage"] = dict(prompt_tokens=995890, completion_tokens=14, total_tokens=995904)
                return dict(completion=packet), None
            projected, raw, native = history(body)
            if mode == "native" and turn == 1:
                self.assertTrue(projected)
            event = (raw + native)[-1]
            self.assertEqual(event["status"], "ok")
            report = json.loads(event["output"])
            if report.get("applied"):
                return dict(text=probe), None
            self.assertEqual(report["exit_code"], 0)
            if report["stdout"] == expected:
                return dict(text="both orders checked"), None
            self.assertEqual((turn, report["stdout"]), (1, "3 7\n3 32\n"))
            return dict(text=edit(reset, "requests=3")), None

        for mode in ("decision", "capacity", "native"):
            for faulty in (False, True):
                for comment in ("", "# option order\n"):
                    with self.subTest(mode=mode, faulty=faulty, comment=comment):
                        initial = script.replace("requests=3", reset) if faulty else script
                        self.source.write_text(comment + initial)
                        args = [PEER, "run", "--provider", "deepseek", "--model", "deepseek-flash",
                                "--memory", mode, "--requests", "4", "--max-tokens", "4096", *self.args,
                                "--", "Preserve both explicit limits in either order. Check the result."]
                        row = interact(args, respond, lambda _: True, chat=True)
                        self.assertEqual((row["exit"], row["answer"]), (0, "both orders checked"), row["diagnostic"])
                        self.assertEqual([r["name"] for r in row["reviews"]],
                                         ["bash", "apply_edits", "bash"] if faulty else ["bash"])
                        self.assertEqual(self.source.read_text(), comment + script)

    def test_nonzero_exit_cannot_settle_arbitrary_effects(self):
        def respond(body, turn):
            if not turn:
                return dict(text=command("printf x >> attempts; exit 1")), None
            latest = history(body)[2][-1]
            if turn == 1:
                self.assertEqual(latest["status"], "error")
                self.assertEqual(json.loads(latest["output"])["exit_code"], 1)
                return dict(text=edit("pending", "ready")), None
            return dict(text=latest["status"]), None

        for volatile in (True, False):
            with self.subTest(volatile=volatile):
                result = self.task(respond, volatile=volatile)
                self.assertEqual(result["exit"], 1, result["diagnostic"])
                self.assertIn("Unconfirmed effect" if volatile else "unresolved_effect", result["diagnostic"])
                self.assertEqual(self.source.read_bytes(), b"pending\n")
                self.assertEqual((self.work/"attempts").read_bytes(), b"x")
                (self.work/"attempts").unlink()

    def test_new_edit_supersedes_previous_verification(self):
        (self.work/"reference").write_text("ready\n")
        versions = []

        def respond(body, turn):
            self.assertNotIn("reference", body["messages"][1]["content"])
            if turn == 0:
                return dict(text=edit("pending", "ready")), None
            _, _, tools = history(body)
            report = json.loads(tools[-1]["output"])
            snapshot = report["check_snapshot"]
            versions.append(report["change"]["after_sha256"])
            if snapshot["verdict"] == "pass":
                self.assertEqual(turn, 1)
                self.assertEqual(snapshot["after_request"], 2)
                return dict(text=edit("ready", "stale")), None
            self.assertEqual(snapshot, dict(after_request=4, verdict="fail"))
            # The final answer cannot override an independent failed check.
            return dict(text="done"), None

        result = self.task(respond, ("--check", "source", "reference", "--check-feedback"))
        self.assertEqual(result["exit"], 1, result["diagnostic"])
        self.assertEqual(versions, [sha256(v).hexdigest() for v in (b"ready\n", b"stale\n")])
        self.assertIn("snapshot=FAIL", result["diagnostic"])

        def review(body, turn):
            self.assertEqual(turn, 0)
            rows = json.loads(body["messages"][1]["content"])["handoff"]
            item, = [row for row in rows if row["kind"] == "file_version"]
            self.assertEqual(item["after_sha256"], versions[-1])
            self.assertEqual((item["request"], item["current_bytes"]), (4, "match"))
            return dict(text=item["verification"]), None

        check = self.task(review, resume=True)
        self.assertEqual(check["answer"], "unknown", check["diagnostic"])

    def test_conflicting_edit_can_be_corrected_with_fresh_approval(self):
        def respond(body, turn):
            if not turn:
                return dict(text=edit("stale", "ready")), None
            _, _, tools = history(body)
            latest = tools[-1]
            facts = json.loads(latest["output"])
            if turn == 1:
                self.assertEqual((latest["status"], facts["error"], facts["applied"]),
                                 ("error", "no_match", False))
                return dict(text=edit("pending", "ready")), None
            self.assertEqual((turn, latest["status"], facts["applied"]), (2, "ok", True))
            return dict(text="updated"), None

        for volatile in (True, False):
            with self.subTest(volatile=volatile):
                self.source.write_bytes(b"pending\n")
                result = self.task(respond, volatile=volatile)
                self.assertEqual(result["exit"], 0, result["diagnostic"])
                self.assertEqual([r["name"] for r in result["reviews"]], ["apply_edits"] * 2)
                self.assertEqual(self.source.read_bytes(), b"ready\n")

    def test_no_store_unconfirmed_effect_freezes_mutation(self):
        def respond(body, turn):
            if not turn:
                return dict(text=command("printf x >> attempts; kill -TERM $$")), None
            _, _, tools = history(body)
            latest = tools[-1]
            if turn == 1:
                self.assertEqual(latest["status"], "error")
                return dict(text=propose("read_file", dict(path="source", offset=0, length=4))), None
            if turn == 2:
                self.assertEqual(json.loads(latest["output"])["content"], "pend")
                return dict(text=edit("pending", "ready")), None
            return dict(text=latest["status"]), None

        result = self.task(respond, volatile=True)
        self.assertEqual([r["name"] for r in result["reviews"]], ["bash"])
        self.assertEqual(result["exit"], 1, result["diagnostic"])
        self.assertIn("Unconfirmed effect", result["diagnostic"])
        self.assertEqual(self.source.read_bytes(), b"pending\n")
        self.assertEqual((self.work/"attempts").read_bytes(), b"x")

    def test_deadline_visible_before_command_and_timeout_still_blocks(self):
        def respond(body, turn):
            limits = json.loads(body["messages"][1]["content"])["bash_limits"]
            self.assertEqual(limits["timeout_ms"], 500)
            self.assertIn("blocked", limits["on_timeout"])
            if not turn:
                return dict(text=command("printf x >> attempts; sleep 8")), None
            _, _, tools = history(body)
            self.assertEqual(tools[-1]["status"], "error")
            self.assertTrue(json.loads(tools[-1]["output"])["timed_out"])
            return dict(text=command("printf y >> attempts")), None

        result = self.task(respond, ("--command-timeout-ms", "500"))
        self.assertEqual(result["exit"], 1, result["diagnostic"])
        self.assertIn("unresolved_effect", result["diagnostic"])
        self.assertEqual((self.work/"attempts").read_bytes(), b"x")
        self.assertEqual(self.rows("SELECT uncertain FROM task_state"), [(1,)])

    def test_legacy_replacement_has_unknown_version(self):
        def legacy(body, turn):
            if not turn:
                return dict(text=edit("pending", "ready")), None
            _, _, tools = history(body)
            change = json.loads(tools[-1]["output"])["change"]
            self.assertNotIn("after_sha256", change)
            return dict(text="ready"), None

        def review(body, turn):
            rows = json.loads(body["messages"][1]["content"])["handoff"]
            item, = [row for row in rows if row["kind"] == "file_version"]
            self.assertIsNone(item["after_sha256"])
            return dict(text=item["current_bytes"]), None

        store = self.config/"manual"
        store.mkdir(mode=0o700)
        first = self.task(legacy, ("--store", store), model="local")
        self.assertEqual(first["exit"], 0, first["diagnostic"])
        result = self.task(review, ("--store", store, "--handoff", "1"))
        self.assertEqual(result["answer"], "unknown", result["diagnostic"])

    def test_explicit_store_signal_prevents_completion(self):
        def respond(body, turn):
            if not turn:
                return dict(text=command("kill -TERM $$")), None
            _, _, tools = history(body)
            self.assertGreater(json.loads(tools[-1]["output"])["signal"], 0)
            return dict(text="done"), None

        store = self.config/"manual"
        store.mkdir(mode=0o700)
        result = self.task(respond, ("--store", store))
        self.assertEqual(result["exit"], 1, result["diagnostic"])
        self.assertIn("published_error", result["diagnostic"])

    def test_signal_is_not_a_settled_exit(self):
        def respond(body, turn):
            if not turn:
                return dict(text=command("printf x >> attempts; kill -TERM $$")), None
            _, _, tools = history(body)
            latest = tools[-1]
            self.assertEqual(latest["status"], "error")
            self.assertGreater(json.loads(latest["output"])["signal"], 0)
            return dict(text=edit("pending", "ready")), None

        result = self.task(respond)
        self.assertEqual(result["exit"], 1, result["diagnostic"])
        self.assertEqual(self.rows("SELECT uncertain FROM task_state"), [(1,)])
        self.assertEqual(self.rows("SELECT count(*) FROM attempts WHERE kind='exited'"), [(0,)])
        self.assertEqual(self.source.read_bytes(), b"pending\n")
        self.assertEqual((self.work/"attempts").read_bytes(), b"x")


if __name__ == "__main__":
    PEER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
