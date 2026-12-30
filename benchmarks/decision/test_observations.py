"""Check the next model input and authorized lookups after real local tool calls."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

from repository import propose
from terminal import interact
from workspace import evidence


def read(path, length=4096):
    return propose("read_file", dict(path=path, offset=0, length=length))


def lookup(view, record=3):
    return propose("read_evidence", dict(record=record, source_revision=view["source_revision"]))


def write(text):
    return propose("write_file", dict(path="src/data", content=text, overwrite=True))


class Observations(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        for directory in ("src", "src/sub", "other"):
            (self.root/directory).mkdir()
            (self.root/directory/"data").write_text("same")
        self.rule = self.root/"src/AGENTS.md"

    def session(self, actions, checkpoint=False, before=None, command=None, jobs=False, permit=None, blocked=None):
        history = []

        def respond(body, turn):
            _, view, raw = evidence(body)
            history.append((view, raw[-1] if raw else None))
            if before:
                before(turn)
            if turn == len(actions):
                return dict(text="done"), None
            step = actions[turn]
            return dict(text=step(view) if callable(step) else step), None

        def authorize(review):
            if permit and review["name"] in ("write_file", "apply_edits") and review["args"]["path"] == "src/data":
                return permit(review)
            return (command is not None and review["name"] == "bash"
                    and review["args"] == command)

        args = [str(PEER), "run", "--model", "local", "--workspace", str(self.root),
                "--allow-read", "--allow-write", "--allow-exec", "--steps", "32", "--requests", "16"]
        if checkpoint:
            args.extend(["--memory", "checkpoint", "--memory-trigger-groups", "3", "--memory-keep-groups", "2"])
        if jobs:
            args.append("--jobs")
        with tempfile.TemporaryDirectory() as directory:
            if STORE:
                args.extend(["--store", directory])
            result = interact(args+["--", "Inspect the project and report the applicable guidance."],
                              respond, authorize)
        if blocked:
            self.assertTrue(STORE)
            self.assertEqual(result["exit"], 1, result["diagnostic"])
            self.assertIn(blocked, result["diagnostic"])
            self.assertEqual(len(history), len(actions))
        else:
            self.assertEqual(result["exit"], 0, result["diagnostic"])
            self.assertEqual(len(history), len(actions)+1)
        if STORE and len(actions) >= (4 if checkpoint else 3):
            self.assertRegex(result["diagnostic"], r"archived_records=[1-9]\d* trace=hot_suffix_only")
        return history

    def test_approval_drift(self):
        target = self.root/"src/data"
        for original in (None, "", "same", "X"*262144):
            for changed in (None, "user"):
                if original == changed:
                    continue
                with self.subTest(original_size=len(original or ""), changed=changed):
                    target.unlink(missing_ok=True)
                    if original is not None:
                        target.write_text(original)
                    calls = []

                    def permit(review):
                        calls.append(review["request"])
                        if changed is None:
                            target.unlink()
                        else:
                            target.write_text(changed)
                        return True

                    history = self.session([write("mine")], permit=permit)
                    self.assertEqual(calls, [2])
                    self.assertEqual(history[-1][1]["status"], "denied")
                    self.assertEqual(target.read_text() if target.exists() else None, changed)
        self.assertFalse(list(target.parent.glob(".mu-write-*")))

    def test_observed_target(self):
        target = self.root/"src/data"
        for first in (None, "", "same", "s"*8200):
            target.unlink(missing_ok=True)
            if first is not None:
                target.write_text(first)
            approved = []

            def update(turn):
                if turn == 1:
                    target.write_text("user")

            def permit(review):
                approved.append(review["args"]["content"])
                return True

            history = self.session([read("src/data", 1), read("other/data"), write("stale"), read("src/data"),
                                    write("fresh"), write("again")], before=update, permit=permit)
            self.assertEqual(history[3][1]["status"], "denied")
            self.assertEqual(json.loads(history[4][1]["output"])["content"], "user")
            self.assertEqual(approved, ["fresh", "again"])
            self.assertEqual(target.read_text(), "again")

    def test_batch_and_history_cannot_refresh(self):
        target = self.root/"src/data"
        deny = lambda review: self.fail("obsolete overwrite reached approval")
        result = self.session([read("src/data")+write("same batch")], permit=deny)
        self.assertEqual(result[-1][1]["status"], "denied")
        for checkpoint in (False, True):
            target.write_text("same")

            def change(turn):
                if turn == 1:
                    target.write_text("user")

            steps = [read("src/data")]+[read("other/data")]*3+[lookup, write("old")]
            history = self.session(steps, checkpoint, before=change, permit=deny)
            self.assertEqual(history[-2][1]["status"], "ok")
            self.assertIn("same", history[-2][1]["output"])
            self.assertEqual(history[-1][1]["status"], "denied")
            self.assertEqual(target.read_text(), "user")

    def test_conflict_requires_current_bytes(self):
        target = self.root/"src/data"
        old, saved = "a=1\nb=1\n", "a=1\nb=2\n"
        item = read("src/data")
        head = read("src/data", 4)
        tail = propose("read_file", dict(path="src/data", offset=4, length=4))
        gap = propose("read_file", dict(path="src/data", offset=7, length=1))
        eof = propose("read_file", dict(path="src/data", offset=8, length=1))
        edit = propose("apply_edits", dict(path="src/data", edits=[dict(old_text="a=1", new_text="a=2")]))
        for setup in ([item], [head], [write(old)], [edit]):
            for first, second in ((head, tail), (tail, head)):
                with self.subTest(setup=setup, order=first):
                    target.write_text("other" if setup == [write(old)] else old)
                    approved = []

                    def update(turn):
                        if turn == 1:
                            target.write_text(saved)
                            os.utime(target, (2, 2))

                    def permit(review):
                        approved.append(review["args"].get("content"))
                        return True

                    steps = setup+[head, gap, eof, write(old), first, second, write(saved.replace("a=1", "a=3"))]
                    history = self.session(steps, before=update, permit=permit, checkpoint=True)
                    self.assertEqual(history[5][1]["status"], "denied")
                    self.assertEqual(history[-1][1]["status"], "ok")
                    self.assertEqual(approved, ([None] if setup == [edit] else [old] if setup == [write(old)] else [])
                                     + ["a=3\nb=2\n"])
                    self.assertEqual(target.read_text(), "a=3\nb=2\n")

    def test_first_review_remembers_drift(self):
        target = self.root/"src/data"
        for original in (None, "", "user"):
            with self.subTest(original=original):
                target.unlink(missing_ok=True)
                if original is not None:
                    target.write_text(original)
                offered = []

                def permit(review):
                    if not offered:
                        target.write_text("user edit")
                    offered.append(review["request"])
                    return True

                history = self.session([write("stale"), write("stale"), read("src/data", 4),
                                        write("stale"), read("src/data"), write("user edit + more")], permit=permit)
                self.assertEqual(offered, [2, 12])
                self.assertEqual([s[1]["status"] for s in history[1:]], ["denied", "denied", "ok", "denied", "ok", "ok"])
                self.assertEqual(target.read_text(), "user edit + more")

    def test_no_cross_version_assembly(self):
        target = self.root/"src/data"
        target.write_text("a=1\nb=1\n")
        approved = []

        def update(turn):
            if turn == 1:
                target.write_text("a=1\nb=2\n")
                os.utime(target, (1, 1))
            if turn == 2:
                target.write_text("a=3\nb=2\n")
                os.utime(target, (2, 2))

        def permit(review):
            approved.append(review["request"])
            return True

        head = read("src/data", 4)
        tail = propose("read_file", dict(path="src/data", offset=4, length=4))
        steps = [read("src/data"), head, tail, write("a=1\nb=3\n"), head+write("wrong batch"), write("a=3\nb=3\n")]
        history = self.session(steps, before=update, permit=permit)
        self.assertEqual(approved, [13])
        self.assertEqual(history[4][1]["status"], "denied")
        self.assertEqual(history[5][1]["status"], "denied")
        self.assertEqual(target.read_text(), "a=3\nb=3\n")

    def test_large_refresh(self):
        target = self.root/"src/data"
        middle = "x"*5000
        target.write_text("one"+middle+"end")
        saved = "user"+middle+"end"
        approved = []

        def update(turn):
            if turn == 1:
                target.write_text(saved)

        def permit(review):
            approved.append(review["request"])
            return True

        def part(offset):
            return propose("read_file", dict(path="src/data", offset=offset, length=4096))

        steps = [part(0), part(4096), write("too early"), part(50000), part(0), write("reviewed")]
        history = self.session(steps, before=update, permit=permit)
        self.assertEqual([s[1]["status"] for s in history[1:]], ["ok", "ok", "denied", "error", "ok", "ok"])
        self.assertEqual(approved, [12])
        self.assertEqual(target.read_text(), "reviewed")

    def test_edit_preserves_user_text(self):
        target = self.root/"src/data"
        target.write_text("a=1\nb=1\n")
        edit = propose("apply_edits", dict(path="src/data", edits=[dict(old_text="a=1", new_text="a=2")]))

        def permit(review):
            self.assertEqual(review["name"], "apply_edits")
            target.write_text("a=1\nb=2\n")
            return True

        def change(turn):
            if turn == 2:
                self.assertEqual(target.read_text(), "a=2\nb=2\n")
                target.write_text("a=2\nb=3\n")

        history = self.session([read("src/data"), edit, write("a=3\nb=2\n")], before=change, permit=permit)
        self.assertEqual(history[-2][1]["status"], "ok")
        self.assertEqual(history[-1][1]["status"], "denied")
        self.assertEqual(target.read_text(), "a=2\nb=3\n")

    def test_edit_does_not_refresh_stale_evidence(self):
        target = self.root/"src/data"
        item = read("src/data")
        edit = propose("apply_edits", dict(path="src/data", edits=[dict(old_text="a=1", new_text="a=2")]))
        again = propose("apply_edits", dict(path="src/data", edits=[dict(old_text="a=2", new_text="a=3")]))
        for size in (0, 2600):
            for prior in ("absent", "stale", "unseen", "current"):
                with self.subTest(size=size, prior=prior):
                    old = "a=1\n"+"x"*size+"\nb=1\n"
                    saved = old.replace("b=1", "b=2")
                    if prior == "absent":
                        target.unlink(missing_ok=True)
                    else:
                        target.write_text(old if prior == "stale" else saved)
                    approved = []

                    def permit(review):
                        if not approved and prior in ("absent", "stale"):
                            target.write_text(saved)
                        approved.append(review["name"])
                        return True

                    prefix = [] if prior == "unseen" else [item]
                    steps = prefix+[edit, again, write(saved if prior == "current" else old), item, write(saved)]
                    history = self.session(steps, checkpoint=True, permit=permit)
                    self.assertEqual([rec[1]["status"] for rec in history[-5:-3]], ["ok", "ok"])
                    initial = json.loads(history[-5][1]["output"])["change"]
                    self.assertEqual(initial["preview_truncated"], bool(size))
                    if size:
                        self.assertNotIn("b=2", initial["after_preview"])
                    updated = json.loads(history[-2][1]["output"])["content"]
                    self.assertEqual(history[-3][1]["status"], "ok" if prior == "current" else "denied")
                    self.assertEqual(updated, saved if prior == "current" else saved.replace("a=1", "a=3"))
                    self.assertEqual(approved, ["apply_edits"]*2 + ["write_file"]*(2 if prior == "current" else 1))
                    self.assertEqual(history[-1][1]["status"], "ok")
                    self.assertEqual(target.read_text(), saved)

    def test_full_proposal_survives_edit(self):
        target = self.root/"src/data"
        edit = propose("apply_edits", dict(path="src/data", edits=[dict(old_text="old", new_text="new")]))
        allow = lambda _: True
        history = self.session([write("old"), edit, write("final")], permit=allow)
        self.assertEqual([r[1]["status"] for r in history[1:]], ["ok", "ok", "ok"])
        self.assertEqual(target.read_text(), "final")
        # An exact conflict leaves both the prior bytes and their evidence intact.
        approvals = []

        def approve(review):
            approvals.append(review["name"])
            if len(approvals) == 4:
                self.assertEqual(target.read_text(), "new")
            return True

        history = self.session([write("old"), edit, edit, write("final")], permit=approve)
        self.assertEqual([r[1]["status"] for r in history[1:]], ["ok", "ok", "error", "ok"])
        conflict = json.loads(history[3][1]["output"])
        self.assertEqual(conflict["error"], "no_match")
        self.assertIs(conflict["applied"], False)
        self.assertEqual(approvals, ["write_file", "apply_edits", "apply_edits", "write_file"])
        self.assertEqual(target.read_text(), "final")

    def test_range_replacement(self):
        for checkpoint in (False, True):
            for length in (4096, 4095):
                for text in ("RED_VERIFIER", "SKY_VERIFIER"):
                    with self.subTest(checkpoint=checkpoint, length=length, text=text):
                        self.rule.write_text(text)
                        steps = [read("src/data"), read("other/data"), read("other/data"),
                                 read("src/data", length), lookup]
                        history = self.session(steps, checkpoint)
                        view, last = history[4]
                        self.assertNotIn("directory_rules", json.loads(last["output"]))
                        self.assertEqual(view["sources"]["src/AGENTS.md"], dict(content=text, observed_at=3))
                        self.assertEqual(history[5][1]["status"] == "ok", length != 4096)

    def test_changed_root_nested_and_deleted(self):
        root = self.root/"AGENTS.md"
        root.write_text("startup")
        self.rule.write_text("parent")
        (self.root/"src/sub/AGENTS.md").write_text("closest")
        (self.root/"other/AGENTS.md").write_text("sibling")

        def change(turn):
            if turn == 0:
                root.write_text("updated")
            if turn == 1:
                self.rule.write_text("")
            if turn == 2:
                (self.root/"src/sub/AGENTS.md").unlink()

        history = self.session([read("src/sub/data")]*3+[read("other/data")]*3, before=change)
        view, _ = history[-1]
        self.assertEqual(view["sources"], {
            "AGENTS.md": dict(content="updated", observed_at=3),
            "src/AGENTS.md": dict(content="", observed_at=6),
            "src/sub/AGENTS.md": dict(content=None, observed_at=9),
            "other/AGENTS.md": dict(content="sibling", observed_at=12)})
        self.assertNotIn("parent", json.dumps(history[3][0]))
        self.assertNotIn("closest", json.dumps(history[3][0]))

    def test_read_error_and_denial(self):
        self.rule.write_text("observed during error")
        denied = propose("write_file", dict(path="src/data", content="unapproved", overwrite=True))
        history = self.session([read("src/missing"), denied]+[read("src/data")]*3)
        view, _ = history[-1]
        self.assertEqual(history[1][1]["status"], "error")
        self.assertEqual(history[2][1]["status"], "denied")
        self.assertEqual(view["sources"]["src/AGENTS.md"]["content"], "observed during error")
        self.assertEqual([e["status"] for e in view["events"]], ["error", "denied"])
        self.assertEqual((self.root/"src/data").read_text(), "same")

    def test_raw_update_supersedes_previous_error(self):
        self.rule.write_text("old directive")

        def change(turn):
            if turn == 3:
                self.rule.write_text("new directive")

        steps = [read("src/missing")]+[read("other/data")]*2+[read("src/data")]*3
        history = self.session(steps, before=change)
        self.assertIn("old directive", json.dumps(history[3][0]))
        view, raw = history[4]
        self.assertNotIn("old directive", json.dumps(view))
        self.assertNotIn("src/AGENTS.md", view.get("sources", {}))
        self.assertIn("new directive", raw["output"])
        view, _ = history[-1]
        self.assertEqual(view["sources"]["src/AGENTS.md"], dict(observed_at=12, content="new directive"))
        self.assertNotIn("old directive", json.dumps(view))
        self.assertIn("error", view["events"][0]["detail"])

    def test_rule_visibility_across_pages(self):
        target = self.root/"src/data"
        page = propose("read_file", dict(path="src/data", offset=1, length=1))
        edit = propose("apply_edits", dict(path="src/data", edits=[dict(old_text="same", new_text="edited")]))
        for rule, changed in (("short", False), ("g"*16384, False), ("g"*16384, True)):
            with self.subTest(length=len(rule), changed=changed):
                target.write_text("same")
                self.rule.write_text(rule)
                approved = []

                def before(turn):
                    if changed and turn == 4:
                        self.rule.write_text("updated")

                def permit(review):
                    approved.append(review["name"])
                    return True

                omitted = len(rule) > 8192
                refresh = omitted and not changed
                steps = [read("src/data", 1)]+[read("other/data")]*3+[page, edit]
                if refresh:
                    steps.extend([read("src/data"), edit])
                history = self.session(steps, checkpoint=True, before=before, permit=permit)
                prior = history[4][0]["sources"]["src/AGENTS.md"]
                self.assertEqual(prior, dict(observed_at=3, omitted=True) if omitted else
                                 dict(observed_at=3, content=rule))
                result = json.loads(history[5][1]["output"])
                self.assertEqual((result["offset"], result["content"]), (1, "a"))
                if changed:
                    self.assertEqual(result["directory_rules"], [dict(source="src/AGENTS.md", content="updated")])
                else:
                    self.assertNotIn("directory_rules", result)
                if refresh:
                    self.assertEqual(history[6][1]["status"], "denied")
                    self.assertIn("offset 0", history[6][1]["output"])
                    reread = json.loads(history[7][1]["output"])
                    self.assertEqual(reread["directory_rules"], [dict(source="src/AGENTS.md", content=rule)])
                self.assertEqual(approved, ["apply_edits"])
                self.assertEqual(history[-1][1]["status"], "ok")
                self.assertEqual(target.read_text(), "edited")

    def test_explicit_omission(self):
        self.rule.write_text('"'*5100)
        history = self.session([read("src/data")]*3+[read("src/AGENTS.md"),
            propose("read_file", dict(path="src/AGENTS.md", offset=3072, length=4096))])
        entry = history[3][0]["sources"]["src/AGENTS.md"]
        self.assertEqual(entry, dict(observed_at=3, omitted=True))
        first, last = [json.loads(item[1]["output"]) for item in history[4:6]]
        self.assertEqual(first["next_offset"], 3072)
        self.assertEqual(last["offset"], first["next_offset"])
        self.assertFalse(last["more"])
        self.assertEqual(first["content"]+last["content"], '"'*5100)

    def test_failure_diagnostics(self):
        command = dict(cwd=".", command="sh check.sh")
        steps = [propose("bash", command)]+[read("src/data")]*3+[lookup]
        for long in (False, True):
            for marker in ("FAIL_AT_BLUE", "FAIL_AT_GOLD"):
                with self.subTest(long=long, marker=marker):
                    noise = "printf '%4096s' . >&2\n" if long else ""
                    (self.root/"check.sh").write_text(f"echo checking\n{noise}echo {marker} >&2\nexit 7\n")
                    history = self.session(steps, command=command)
                    raw = json.loads(history[1][1]["output"])
                    self.assertEqual(raw["exit_code"], 7)
                    view = history[-2][0]
                    event, = view["events"]
                    self.assertEqual((event["status"], event["record"]), ("error", 3))
                    if long:
                        self.assertTrue(raw["stderr_truncated"])
                        self.assertTrue(raw["stderr_tail"]["text"].endswith(marker+"\n"))
                        self.assertIn("stderr_truncated=yes", event["detail"])
                    else:
                        self.assertIn("stdout=omitted stderr_text="+marker+"\n", event["detail"])
                    self.assertEqual(history[-1][1]["status"], "ok")
                    self.assertIn(marker, history[-1][1]["output"])

    def test_denied_command_after_rebuild(self):
        checks = [dict(cwd=".", command="sh check.sh "+part) for part in ("src", "other")]
        (self.root/"check.sh").write_text(
            'test "$(cat "$1/data")" = ready || { echo "repair=$1" >&2; exit 7; }\n')

        def decide(body, turn):
            if turn == 0:
                return propose("bash", denied)
            _, view, raw = evidence(body)
            last = raw[-1]
            if turn == 1:
                self.assertEqual(last["status"], "denied")
                return read("src/data")
            if turn == 2:
                return read("other/data")

            # The same two reads follow either denial. Choose from the event,
            # then ask for fresh approval even for the remaining check.
            event = view["events"][0]
            self.assertEqual((event["tool"], event["status"], event["record"]), ("bash", "denied", 3))
            self.assertNotIn("detail", event)
            if "key" not in event:
                return "unknown"
            blocked = json.loads(event["key"])
            candidate, = [c for c in checks if c != blocked]
            if turn == 3:
                return propose("bash", candidate)
            if last["status"] == "denied":
                return "both denied" if turn == 4 else "unknown"
            result = json.loads(last["output"])
            if last["status"] == "ok" and result.get("applied") is True:
                return propose("bash", candidate)
            if last["status"] == "ok" and result.get("exit_code") == 0:
                return "one passed, one denied"
            if result.get("exit_code") == 7 and result["stderr"] in ("repair=src\n", "repair=other\n"):
                path = result["stderr"].strip().split("=")[1] + "/data"
                edit = dict(old_text="same", new_text="ready")
                return propose("apply_edits", dict(path=path, edits=[edit]))
            return "unknown"

        def approve(item):
            reviews.append(item["name"])
            if item["name"] == "bash":
                return permit and item["args"] == allowed
            return (item["name"] == "apply_edits" and item["args"] == dict(
                path=target, edits=[dict(old_text="same", new_text="ready")]))

        args = [str(PEER), "run", "--model", "local", "--workspace", str(self.root),
                "--allow-read", "--allow-exec", "--allow-write", "--steps", "20", "--requests", "8"]
        for denied, allowed in (checks, checks[::-1]):
            target = allowed["command"].split()[-1] + "/data"
            untouched = self.root/(denied["command"].split()[-1] + "/data")
            for initial, permit in (("same", True), ("ready", True), ("same", False)):
                with self.subTest(denied=denied, initial=initial, permit=permit), tempfile.TemporaryDirectory() as folder:
                    (self.root/target).write_text(initial)
                    untouched.write_text("same")
                    reviews = []
                    command = args + (["--store", folder] if STORE else [])
                    command.extend(["--", "Run the permitted checks and repair failures."])
                    result = interact(command, lambda body, turn: (dict(text=decide(body, turn)), None), approve)
                    self.assertEqual(untouched.read_text(), "same")
                    repair = permit and initial == "same"
                    if STORE and repair:
                        # The failed process is an unresolved effect in a durable
                        # journal. Even an approved repair must not run yet.
                        self.assertEqual(result["exit"], 1)
                        self.assertIn("unresolved_effect run=1 request=8 state=published_error blocked_request=10",
                                      result["diagnostic"])
                        self.assertEqual(reviews, ["bash", "bash", "apply_edits"])
                        self.assertEqual((self.root/target).read_text(), initial)
                        continue
                    self.assertEqual(result["exit"], 0, result["diagnostic"])
                    self.assertEqual(result["answer"], "one passed, one denied" if permit else "both denied")
                    self.assertEqual(reviews, ["bash", "bash"] + (["apply_edits", "bash"] if repair else []))
                    self.assertEqual((self.root/target).read_text(), "ready" if permit else initial)

    def test_activity_after_failed_check_in_batch(self):
        # Reclaim the first decision before a later check fails. Its successor
        # can be approved without ever reaching execution in a durable run.
        for code in (1, 0):
            with self.subTest(exit=code), tempfile.TemporaryDirectory() as folder:
                counter = self.root/"count"
                commands = [dict(cwd=".", command=cmd) for cmd in
                            (f"echo checked; exit {code}", "printf x >> count")]
                batch = "".join(propose("bash", cmd) for cmd in commands)
                steps = [read("src/data")]*4 + [batch, "done"]
                args = [str(PEER), "run", "--model", "local", "--workspace", str(self.root),
                        "--allow-read", "--allow-exec", "--activity", "--requests", "8", "--steps", "24"]
                if STORE:
                    args += ["--store", folder]
                result = interact(args + ["--", "Check this workspace."],
                                  lambda _, i: (dict(text=steps[i]), None),
                                  lambda v: v["name"] == "bash" and v["args"] == commands[v["action"]-1])
                blocked = bool(STORE and code)
                log = result["diagnostic"]
                self.assertEqual(result["exit"], int(blocked))
                self.assertEqual([v["allowed"] for v in result["reviews"]], [True, True])
                self.assertEqual(len(result["trace"]), 5 if blocked else 6)
                if STORE:
                    self.assertIn("trace=hot_suffix_only", log)
                if blocked:
                    self.assertIn("request=10 state=published_error blocked_request=11", log)
                    self.assertFalse(counter.exists())
                else:
                    self.assertEqual(counter.read_bytes(), b"x")
                    counter.unlink()
                self.assertNotIn("Activity report incomplete", log)
                self.assertIn("activity turn=0 observed request=2 ", log)
                self.assertIn(f"observed request=10 model=9 action=1 status={'error' if code else 'ok'}", log)
                self.assertIn("proposed model=9 action=2 tool=bash", log)
                self.assertEqual("observed request=11 " in log, not blocked)

    def test_log_reference_is_historical(self):
        command = dict(cwd=".", command="sh check.sh")
        (self.root/"check.sh").write_text("printf '%5000s' .\necho end\nexit 7\n")
        steps = [propose("bash", command)]+[read("src/data")]*3
        for enabled in (False, True):
            history = self.session(steps, command=command, jobs=enabled)
            raw = json.loads(history[1][1]["output"])
            detail = history[-1][0]["events"][0]["detail"]
            self.assertIn(f'log_job={raw["log_job"]} retention=last_2_truncated', detail)


if __name__ == "__main__":
    PEER = Path(sys.argv.pop(1))
    STORE = "--store" in sys.argv
    if STORE:
        sys.argv.remove("--store")
    unittest.main()
