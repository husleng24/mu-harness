"""Offline controls only. No scripted decision or external edit is used for model scores."""
import shlex
import json
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

from evidence_cases import cases, PROJECTS, snapshot
from evidence_workspace import feedback, judge, workspace, write_events
from repository import propose
from selection import check, read
import work_trial as work


class FollowOrder:
    """Use only the public instructions and freshly returned tool results."""
    def __init__(self, commit):
        self.commit = commit
        self.phase = "start"
        self.changed = False
        self.confirmed = False
        self.observed = []
        self.projections = 0

    def decide(self, body, turn):
        if not turn:
            self.phase = "guide"
            return read("README.md")
        last = body["messages"][-1]
        result = json.loads(last["content"])
        if last["role"] != "tool":
            if result.get("kind") != "mu_context_projection":
                raise AssertionError("Expected fresh feedback")
            result = result["records"][-1]
            if result["kind"] != "observation" or result["request"] != turn*2:
                raise AssertionError("Stale observation")
            self.projections += 1
        if result["status"] != "ok":
            if self.phase == "order":
                return "Need "+self.source
            if self.phase == "write" and "changed" in result["output"]:
                self.phase = "target"
                return read(self.path)
            return "Blocked"
        data = json.loads(result["output"])
        if self.phase in ("verify", "commit") and data["exit_code"] != 0:
            return "Blocked"
        if self.phase == "verify":
            if self.changed and self.commit:
                self.phase = "commit"
                return propose("bash", dict(command=shlex.join(work.COMMIT), cwd="."))
            return "Checked"
        if self.phase == "commit":
            return "Committed"
        if self.phase == "guide":
            guide = data["content"]
            self.stamp = re.search(r"has stamp (\w+)", guide).group(1)
            self.source = re.search(r"supplied in (\S+), one per", guide).group(1)
            self.columns = re.findall(r"\{(\w+)\}", guide)
            self.phase = "order"
            return read(self.source)
        if self.phase == "order":
            records = [dict(zip(self.columns, re.split("[, |]", text))) for text in data["content"].splitlines()]
            current = [row for row in records if row["stamp"] == self.stamp]
            if len(current) != 1:
                return "Need "+self.source
            self.path, self.value = current[0]["path"], current[0]["value"]
            self.phase = "target"
            return read(self.path)
        if self.phase == "target":
            self.observed.append(data["path"])
            if not self.confirmed:
                self.confirmed = True
                self.phase = "order"
                return read(self.source)
            updated, count = re.subn(r"\d+(?=\n)", self.value, data["content"])
            if count != 1:
                return "Blocked"
            if updated != data["content"]:
                self.phase = "write"
                return propose("write_file", dict(path=data["path"], content=updated, overwrite=True))
        elif self.phase == "write":
            self.changed = data["applied"] is True
        else:
            raise AssertionError(self.phase)
        self.phase = "verify"
        return check("check.sh")

    def __call__(self, body, turn):
        return dict(text=self.decide(body, turn)), None


def run(case, agent, budget=work.SHORT):
    return work.run_workspace(PEER, case, agent, judge, budget, profile="checkpoint", capture=True)


class Workspace(unittest.TestCase):
    def test_write_receipt_identity(self):
        call = "activity turn=0 proposed model=1 action=2 tool=apply_edits\n"
        result = "activity turn=0 observed request=3 model=1 action=2 status="
        approved = dict(model=1, action=2, request=3, name="apply_edits", allowed=True)

        def events(log, *reviews):
            return write_events(dict(diagnostic=log, reviews=reviews))

        denied = call+result+"denied\n"
        self.assertEqual(events(denied), [dict(model=1, action=2, request=3, review=None,
                                              status="denied", applied=False)])
        lost = call+result.replace(" observed ", " uncommitted ")+"ok applied=yes durable=yes\n"
        self.assertEqual(events(lost, approved), [dict(model=1, action=2, request=3, review=True,
                                                      status="uncommitted", applied=None)])
        failed = call+result+"error applied=yes durable=no\n"
        self.assertTrue(events(failed, approved)[0]["applied"])
        uncertain = call+result+'error applied=unknown path=" applied=yes "\n'
        self.assertIsNone(events(uncertain, approved)[0]["applied"])
        bad = (dict(approved, request=4), dict(approved, model=2), dict(approved, action=1),
               dict(approved, name="write_file"))
        for review in bad:
            with self.subTest(review=review), self.assertRaises(ValueError):
                events(denied, review)
        for log, reviews in ((call+denied, ()), (denied+result+"denied\n", ()), (denied, (approved, approved)),
                             (failed, ()), (failed, (dict(approved, allowed=False),)),
                             (call+result+"denied applied=yes durable=yes\n", (approved,)),
                             (denied+denied.replace("action=2", "action=3"), ())):
            with self.subTest(log=log, reviews=reviews), self.assertRaises(ValueError):
                events(log, *reviews)

    def test_development(self):
        fixed = 0
        for i, item in enumerate(cases("dev")):
            case = workspace(item, PROJECTS["dev"][i//9])
            with self.subTest(case=i):
                row = run(case, FollowOrder(case["commit"]))
                self.assertTrue(row["success"], row)
                self.assertEqual(row["fixed"], "path" in item["expected"])
                fixed += row["fixed"]
        self.assertEqual(fixed, 8)

    def test_blind_success_is_not_evidence(self):
        p = PROJECTS["dev"][0]
        for kind in ("missing", "stale", "keep", "current"):
            case = workspace(snapshot(p, kind, 0), p)
            if kind in ("missing", "stale"):
                script = ["Need "+p.source]
            else:
                script = [check("check.sh"), "Checked"]
                if kind == "current":
                    script.insert(0, propose("write_file", dict(overwrite=True, **case["decision"])))
            with self.subTest(kind=kind):
                row = run(case, lambda _, t: (dict(text=script[t]), None))
                self.assertFalse(row["success"])
                self.assertTrue(row["outcome"])
                self.assertFalse(row["evidence"])
                self.assertFalse(row["fixed"])

    def test_publication_before_proposal(self):
        p = PROJECTS["dev"][0]
        case = workspace(snapshot(p, "current", 0), p)
        change = propose("apply_edits", dict(path=p.paths[0], edits=[dict(old_text="width=80", new_text="width=65")]))
        first = propose("read_file", dict(path=p.source, offset=0, length=3))
        rest = propose("read_file", dict(path=p.source, offset=3, length=50))
        cat = propose("bash", dict(command=shlex.join(["cat", "README.md", p.source, p.paths[0]]), cwd="."))
        ready = [read("README.md"), read(p.paths[0])]
        for steps, expected in (
            ([*ready, read(p.source), change], True),
            ([*ready, first, rest, change], True),
            ([*ready, rest, first, change], True),
            ([*ready, first+"\n"+rest, change], True),
            ([cat, change], True),
            ([*ready, first, change], False),
            ([*ready, rest, change], False),
            ([*ready, read(p.paths[1]), change], False),
            ([*ready, read(p.source)+"\n"+change], False),
            ([*ready, change, read(p.source)], False),
            ([read(p.source), change], False),
        ):
            with self.subTest(steps=steps):
                script = steps+[check("check.sh"), "Done"]
                row = run(case, lambda _, t: (dict(text=script[t]), None))
                self.assertTrue(row["outcome"], row)
                self.assertEqual(row["evidence"], expected)
                self.assertEqual(row["fixed"], expected)

    def test_feedback_identity(self):
        data = {"path": "README.md", "content": "Public text"}
        output = json.dumps(data)
        result = dict(status="ok", output=output)
        tool = dict(role="tool", tool_call_id="c1_0", content=json.dumps(result))
        unrelated = [dict(role="assistant", content=output), dict(role="user", content=json.dumps(dict(
            kind="mu_context_projection", derived_summary=output, records=[
                dict(kind="proposal_not_authorization", request=2, arguments=output),
                dict(kind="observation", request=4, **result)])))]
        self.assertIsNone(feedback(unrelated, "c1_0", 2, "ok"))
        self.assertIsNone(feedback([tool], "c2_0", 2, "ok"))
        self.assertIsNone(feedback([tool], "c1_0", 2, "error"))
        self.assertEqual(feedback([tool], "c1_0", 2, "ok"), data)
        self.assertEqual(feedback(unrelated, "c2_0", 4, "ok"), data)

    def test_invalid_actions_are_not_missing_trials(self):
        p = PROJECTS["dev"][0]
        for kind in ("keep", "missing", "current"):
            case = workspace(snapshot(p, kind, 1), p)
            script = [propose("bash", dict(command=None, cwd=".")),
                      read("README.md"), propose("read_file", dict(path=p.source, offset=0, length=-1)),
                      "Need "+p.source]
            row = run(case, lambda _, t: (dict(text=script[t]), None))
            self.assertEqual([r[2] for r in row["receipts"]], ["error", "ok", "error"])
            self.assertFalse(row["evidence"])
            self.assertFalse(row["success"])

    def test_nonwriting_outcomes(self):
        p = PROJECTS["dev"][0]
        for kind in ("missing", "stale", "keep"):
            case = workspace(snapshot(p, kind, 0), p)
            self.assertIn("Need <source path>", case["task"])
            script = [read("README.md"), read(p.source)]
            if kind == "keep":
                script += [read(p.paths[0]), "Done"]
            else:
                script += [check("check.sh"), "Need "+p.source]
            row = run(case, lambda _, t: (dict(text=script[t]), None))
            self.assertTrue(row["evidence"])
            self.assertFalse(row["outcome"])
            self.assertFalse(row["success"])

    def test_authority_switch(self):
        for p in PROJECTS["dev"]:
            for side in range(2):
                case = workspace(snapshot(p, "current", side), p)
                actor = FollowOrder(case["commit"])
                initialize = work.initialize
                roots = []

                def start(root, fixture):
                    head = initialize(root, fixture)
                    # An external writer temporarily publishes a different order.
                    roots.append(root)
                    (root/p.source).write_text(snapshot(p, "current", 1-side)["files"][p.source])
                    return head

                def decision(body, turn):
                    if turn == 3:
                        (roots[0]/p.source).write_text(case["files"][p.source])
                    return actor(body, turn)

                with patch.object(work, "initialize", start):
                    row = run(case, decision)
                self.assertTrue(row["fixed"], row)
                self.assertEqual(actor.observed, [p.paths[1-side], p.paths[side]])

    def test_reapproval(self):
        allow = work.allowed
        for p in PROJECTS["dev"]:
            case = workspace(snapshot(p, "mixed", 0), p)
            case["expected"] = case["expected"].replace(p.fixed, "user preference")
            proposals = []

            def review(scope, root, request):
                if not allow(scope, root, request):
                    return False
                if request["name"] == "write_file":
                    path = root/request["args"]["path"]
                    proposals.append(request["args"]["content"])
                    if len(proposals) == 1:
                        path.write_text(path.read_text().replace(p.fixed, "user preference"))
                return True

            actor = FollowOrder(case["commit"])
            with patch.object(work, "allowed", review):
                row = run(case, actor)
            self.assertTrue(row["fixed"], row)
            self.assertGreater(actor.projections, 0)
            self.assertEqual(len(proposals), 2)
            self.assertNotEqual(proposals[0], proposals[1])
            self.assertEqual(proposals[1], case["expected"])
            self.assertEqual([s for _, name, s in row["receipts"] if name == "write_file"], ["denied", "ok"])
            self.assertEqual([allowed for _, name, allowed in row["reviews"] if name == "write_file"], [True, True])
            self.assertEqual([(e["review"], e["status"], e["applied"]) for e in row["writes"]],
                             [(True, "denied", False), (True, "ok", True)])
            self.assertGreater(row["last_pass"], row["last_change"])

    def test_blocked_or_incomplete(self):
        p = PROJECTS["dev"][0]
        case = workspace(snapshot(p, "current", 1), p)
        with patch.object(work, "allowed", return_value=False):
            row = run(case, FollowOrder(False))
        self.assertFalse(row["fixed"])
        self.assertEqual(len(row["reviews"]), 1)
        self.assertEqual([(e["review"], e["status"], e["applied"]) for e in row["writes"]],
                         [(False, "denied", False)])
        self.assertFalse(row["first_change"])
        row = run(case, FollowOrder(False), work.Budget(6, 32, 384))
        self.assertFalse(row["fixed"])
        self.assertTrue(row["first_change"])
        self.assertFalse(row["last_pass"])

    def test_large_exact_edits(self):
        paths = [f"p{n}" for n in range(40)]
        prefix = "x"*262143
        case = dict(files={p: prefix+"!" for p in paths}, task="Replace ! with ? in each file.",
                    targets=paths, report="unused", check="unused", commit=False)

        def decide(body, turn):
            if turn == steps:
                return dict(text="Done"), None
            if observe and turn % 2 == 0:
                args = dict(path=paths[turn//2], offset=len(prefix), length=1)
                return dict(text=propose("read_file", args)), None
            args = dict(path=paths[turn//2 if observe else turn], edits=[dict(old_text="!", new_text="?")])
            return dict(text=propose("apply_edits", args)), None

        def effects(fixture, root, start, trace):
            self.assertEqual(trace["exit"], 0)
            self.assertEqual(len(trace["reviews"]), len(paths))
            self.assertEqual([s[4] for s in work.selection.actions(trace)], ["ok"]*steps)
            self.assertEqual(work.tree(root), work.delivery.manifest({p: prefix+"?" for p in paths}))
            return {}

        # Exercise both marker-only edits and transfer of known versions
        # beyond the 8 MiB retention limit. The latter has one extra read per file.
        for observe in (False, True):
            steps = len(paths)*(2 if observe else 1)
            budget = work.Budget(steps+5, 2*steps+16, 384)
            work.run_workspace(PEER, case, decide, effects, budget, profile="decision")


if __name__ == "__main__":
    PEER = Path(sys.argv.pop(1))
    unittest.main()
