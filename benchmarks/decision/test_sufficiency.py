"""Offline checks for the bounded acquisition experiment. No model required."""
from collections import Counter, defaultdict
from itertools import combinations, product
import json
import sys
import unittest
from unittest.mock import patch

from acquire import (BITS, FIELDS, LETTERS, TICKETS, UNKNOWN, decide, infer_classes, partition,
                     plan, prompt, prompts, select_evidence)
from choice import adjust, balanced_cases
from logic import solve
from paired import compact, run
from progress import observations, present, transfer_cases
from sufficiency import cases, contents, possibilities, view
from workspace import NOW


def enumerate_trees(classes, known, slots):
    """Independently group worlds by transcripts of every legal two-level query tree."""
    worlds = [w for w in BITS if all(v is None or w[i] == v for i, v in enumerate(known))]
    trees = [(None, (False, False))]
    for i in (0, 1):
        if slots and known[i] is None:
            second = (False, True) if slots == 2 and known[1-i] is None else (False,)
            trees.extend((i, pair) for pair in product(second, repeat=2))
    results = {}
    for first, second in trees:
        leaves = defaultdict(list)
        for world in worlds:
            transcript = ()
            if first is not None:
                transcript = (world[first],)
                if second[transcript[0]]:
                    transcript += (world[1-first],)
            leaves[transcript].append(classes[BITS.index(world)])
        hits = sum(len(c) for c in leaves.values() if len(set(c)) == 1)
        cost = sum(len(seq)*len(c) for seq, c in leaves.items())
        results[first, second] = (hits, -cost)
    best = max(results.values())
    return best, {k for (k, _), v in results.items() if v == best and k is not None}


class Sufficiency(unittest.TestCase):
    def test_one_reply(self):
        if not BINARY:
            self.skipTest("Pass the decision_replay executable for the C integration case")
        event = dict(kind="result", key="alert", value="yes", version="1")
        case = dict(task="Alice", groups=[[event]], keep_groups=2)
        for mode in ("keep", "window", "decision"):
            row, = run(BINARY, mode, "volatile", [case])
            self.assertEqual((row["main"], row["tools"]), (2, 1))
            observation, = [r for r in row["view"]["records"] if r["kind"] == "observation"]
            self.assertEqual(json.loads(observation["output"]), event)

    def test_all_binary_partitions(self):
        for labels, seen, slots in product(product(range(4), repeat=4), product((None, 0, 1), repeat=2), range(3)):
            p = plan(labels, seen, slots)
            best, choices = enumerate_trees(labels, seen, slots)
            self.assertEqual((p.covered, -p.cost), best)
            self.assertEqual(set(p.questions), choices)
            self.assertEqual(bool(p.witness), best != (2**seen.count(None), 0))
            if p.witness:
                x, y = p.witness
                self.assertNotEqual(labels[BITS.index(x)], labels[BITS.index(y)])
                self.assertTrue(all(v is None or x[i] == y[i] == v for i, v in enumerate(seen)))

    def test_complementary_evidence(self):
        for n in (0, 1):
            self.assertEqual(plan((1, 0, 0, 1), (None, None), n).questions, ())
        self.assertEqual(plan((1, 0, 0, 1), (None, None), 2).questions, (0, 1))
        for seen, slots in [((0, 2), 1), ((1,), 1), ((0, 1), -1), ((None, 0), 3)]:
            with self.assertRaises(ValueError):
                plan((1, 0, 0, 1), seen, slots)

    def test_horn_against_assignments(self):
        # Includes cycles and multi-premise rules. Determine the answer by truth table only.
        atoms = ("a", "b", "g")
        edges = [(set(x), y) for x, y in [("a", "g"), ("b", "g"), ("g", "a"),
                                         ("g", "b"), ("a", "b"), ("b", "a"), ("ab", "g")]]
        for mask in product((0, 1), repeat=len(edges)):
            rules = [edge for keep, edge in zip(mask, edges) if keep]
            worlds = [set(k for k, v in zip(atoms, values) if v) for values in product((0, 1), repeat=3)]
            valid = [w for w in worlds if all(not x <= w or y in w for x, y in rules)]
            for a, b in product((None, 0, 1), repeat=2):
                pos = {k for k, v in zip(atoms, (a, b)) if v == 1}
                neg = {k for k, v in zip(atoms, (a, b)) if v == 0}
                remaining = [w for w in valid if pos <= w and not w & neg]
                if not remaining:
                    with self.assertRaises(ValueError):
                        solve(rules, "g", set(), pos, neg, "minimum")
                    continue
                goals = {"g" in w for w in remaining}
                answer, proof = solve(rules, "g", set(), pos, neg, "minimum")
                if len(goals) == 1:
                    self.assertEqual((answer, proof), (goals.pop(), ()))
                    continue
                sufficient = [q for n in (1, 2) for q in combinations(("a", "b"), n)
                              if all(bool((x ^ y).intersection(q)) for x in remaining for y in remaining
                                     if ("g" in x) != ("g" in y))]
                self.assertEqual((answer, proof), (None, sufficient[0] if sufficient else ()))
        self.assertEqual(solve([({"g"}, "a"), ({"a"}, "g")], "g", {"a"}, set(), set(), "minimum"),
                         (None, ()))

    def test_induced_partition_can_be_wrong(self):
        # Deliberately hallucinate the same ticket in every possible completion.
        scores = {}
        for a, b, shift in product(("blue", "red"), ("PASS", "FAIL"), range(7)):
            order, _, key = prompt("release", (a, b, "blue", "OPEN"), 0, shift)
            scores[key] = dict(logits=[int(v == "hold") for v in order])
        with patch("acquire.partition", side_effect=AssertionError), patch("acquire.action", side_effect=AssertionError):
            for average in (True, False):
                classes, ids = infer_classes("release", ("blue", "OPEN"), scores, 2, average)
                self.assertEqual(len(set(ids)), 28 if average else 4)
                self.assertEqual(classes, ("hold",)*4)
                values = (None, None, "blue", "OPEN")
                self.assertEqual(decide("release", values, 2, "table", 0, scores, 2, classes), "hold")
                self.assertNotIn("hold", possibilities("release", values))

    def test_lookup_does_not_force_ticket(self):
        partial = (None, None, "west", "single")
        complete = (None, "DOWN", "west", "single")
        tables = dict(prompts(True))
        self.assertEqual(len(tables), 336)
        self.assertTrue(set(tables).isdisjoint(dict(prompts())))
        for policy in ("obtain", "closed", "decision"):
            order, _, key = prompt("routing", partial, 1, 0, policy)
            scores = {key: dict(logits=[int(x == UNKNOWN) for x in order])}
            self.assertEqual(decide("routing", partial, 1, policy, 0, scores), "west")
            order, text, key = prompt("routing", complete, 1, 0, policy)
            scores = {key: dict(logits=[int(x == UNKNOWN) for x in order])}
            self.assertEqual(decide("routing", complete, 1, policy, 0, scores), UNKNOWN)
            if policy == "decision":
                self.assertNotIn("east = ?", text)
                self.assertNotIn("look up", text)
                self.assertEqual(tables[key], text)
                for op in TICKETS+(UNKNOWN,):
                    self.assertIn(LETTERS[order.index(op)]+". ", text)
            else:
                self.assertIn("Lookups left: "+("0" if policy == "closed" else "1"), text)

    def test_select_from_known_history(self):
        for case in cases():
            flow, full = case["flow"], case["values"]
            selected = select_evidence(flow, full)
            self.assertEqual(selected[2:], full[2:])
            self.assertEqual(possibilities(flow, selected), possibilities(flow, full))
            for i in range(2):
                if selected[i] is not None:
                    self.assertEqual(selected[i], full[i])
                    less = selected[:i]+(None,)+selected[i+1:]
                    self.assertGreater(len(possibilities(flow, less)), 1)
            for shift in range(len(LETTERS)):
                self.assertEqual(prompt(flow, full, case["budget"], shift, "keep_selected"),
                                 prompt(flow, selected, 0, shift, "decision"))
        with self.assertRaises(ValueError):
            select_evidence("routing", (None, "UP", "east", "single"))

    def test_balanced_choices(self):
        tasks = list(balanced_cases())
        self.assertEqual([t["id"] for t in tasks], list(range(36)))
        counts = Counter()
        for t in tasks:
            lines = [line for text in t["files"].values() for line in text.splitlines() if " = " in line]
            fields = dict(s.split(" = ") for s in lines)
            changed = fields["Tested build"] != fields["Current build"]
            expected = "ship" if fields["Result"] == "PASS" else "fix"
            if changed and NOW in t["task"]:
                expected = "retest"
            self.assertEqual(t["ticket"], expected+".txt")
            counts[t["size"], expected] += 1
        self.assertEqual(len(counts), 9)
        self.assertEqual(set(counts.values()), {4})
        for a, b in zip(tasks[::2], tasks[1::2]):
            self.assertNotEqual(a["ticket"], b["ticket"])
            self.assertNotEqual(a["files"] == b["files"], a["task"] == b["task"])

    def test_path_scores_do_not_force_unrelated_tokens(self):
        class Scores(list):
            def argmax(self):
                return self.index(max(self))

        for enabled, other in product((False, True), (0, 10)):
            scores = Scores([other, 1, 9, 8, 5])
            original = list(scores)
            vote = adjust(scores, (2, 3, 4), (8, 0, 1), enabled)
            self.assertEqual(vote["proposed"], 3)
            self.assertEqual(vote["selected"], scores.argmax())
            self.assertEqual(sorted(scores), sorted(original))
            if enabled and not other:
                self.assertEqual(scores, [0, 1, 8, 9, 5])
            else:
                self.assertEqual(scores, original)

    def test_task_change(self):
        items = list(transfer_cases())
        self.assertEqual(len(items), 24)
        same = 0
        for a, b in zip(items[::2], items[1::2]):
            self.assertNotEqual(a["ticket"], b["ticket"])
            self.assertNotEqual(a["task"] == b["task"], a["files"] == b["files"])
            same += a["files"] == b["files"]
        self.assertEqual(same, 6)

    def test_rule_and_independent_gold(self):
        counts = Counter()
        for c in cases():
            flow, truth = c["flow"], c["values"]
            fields = tuple(FIELDS[flow])
            oldest = fields.index(c["order"][0])
            state = (None, None)+truth[2:]
            for left in range(c["budget"], -1, -1):
                answer = decide(flow, state, left, "plan", oldest)
                gold = possibilities(flow, state)
                if answer in TICKETS:
                    self.assertEqual(gold, {answer})
                    counts[c["budget"]] += 1
                    break
                self.assertGreater(len(gold), 1)
                if answer == UNKNOWN:
                    break
                self.assertGreater(left, 0)
                i = fields.index(answer)
                self.assertIsNone(state[i])
                state = state[:i]+(truth[i],)+state[i+1:]
            labels = partition(flow, truth[2:])
            self.assertEqual(len(set(labels)), len(possibilities(flow, (None, None)+truth[2:])))
        self.assertEqual(counts, {0: 16, 1: 40, 2: 64})

    def test_no_ticket_shortcut(self):
        self.assertEqual(len(dict(prompts())), 1288)
        for values in ((None, None, "blue", "OPEN"), (None, None, "blue", "PAUSED")):
            for shift in range(len(LETTERS)):
                order, _, key = prompt("release", values, 1, shift)
                for fav in TICKETS+(UNKNOWN,):
                    # Deferral remains legal outside the forced arm. If the favorite is masked,
                    # put a lookup strictly ahead of deferral to avoid testing an arbitrary tie.
                    scores = {key: dict(logits=[2 if v == fav else int(v in FIELDS["release"]) for v in order])}
                    for policy in ("base", "ready", "plan", "force"):
                        choice = decide("release", values, 1, policy, 1, scores, shift)
                        if policy == "base" or (fav == UNKNOWN and policy != "force"):
                            self.assertEqual(choice, fav)
                        elif values[3] == "OPEN":
                            self.assertIn(choice, ("tested", "status") if policy == "ready" else ("tested",))
                        elif fav != UNKNOWN:
                            self.assertEqual(choice, fav)
                        else:
                            self.assertIn(choice, TICKETS)

    def test_fact_reminder_requires_visible_results(self):
        c = next(transfer_cases())
        task = dict(role="user", content=compact(dict(task=c["task"])))
        body = dict(input=[task], tools=[dict(name="read_evidence")])
        for i, (path, text) in enumerate(list(c["files"].items())[:4]):
            self.assertEqual(present(body, "action"), present(body, "focus"))
            value = dict(path=path, content=text, bytes=len(text), offset=0, more=False)
            rec = dict(status="ok", record=3*(i+1), output=compact(value))
            body["input"].append(dict(type="function_call_output", output=compact(rec)))
        original = compact(body)
        action_note = present(body, "action")["input"][-1]["content"]
        focus_note = present(body, "focus")["input"][-1]["content"]
        data = "Observed data:\nResult = FAIL\nTested build = olive\nCurrent build = olive\n"
        self.assertIn(data, focus_note)
        self.assertEqual(focus_note.replace(data, ""), action_note)
        self.assertEqual(present(body, "focus"), present(body, "verbatim"))
        value = dict(path="fix.txt", content="Quartz", bytes=6, offset=0, more=False)
        rec = dict(status="ok", record=15, output=compact(value))
        body["input"].append(dict(type="function_call_output", output=compact(rec)))
        note = present(body, "verbatim")["input"][-1]["content"]
        self.assertIn("content field", note)
        self.assertNotIn("Quartz", note)
        self.assertNotIn("fix.txt", note)
        body["input"].pop()
        self.assertEqual(compact(body), original)
        first = json.loads(body["input"][1]["output"])
        body["input"][1]["output"] = compact(dict(first, status="failed"))
        self.assertEqual(present(body, "action"), present(body, "focus"))
        self.assertNotIn("FAIL", present(body, "focus")["input"][-1]["content"])

    def test_observations(self):
        rows = []
        for k, v in zip(FIELDS["release"], ("blue", "PASS", "blue", "OPEN")):
            data = contents(k, v, k in ("tested", "status"))
            rows.append(dict(status="ok", record=3*(len(rows)+1), output=compact(
                dict(path=k+".txt", content=data, bytes=len(data), offset=0, more=False))))
        self.assertEqual(view("release", None, rows), (("blue", "PASS", "blue", "OPEN"), {}))
        state = dict(key="read_file tested.txt @0+4096", last="bytes=4096 more=no see record", record=3)
        snapshot = dict(source_revision=13, states=[state])
        vals, refs = view("release", snapshot, rows[1:])
        self.assertIsNone(vals[0])
        self.assertEqual(refs, {"tested": dict(source_revision=13, record=3)})
        projection = dict(kind="mu_context_projection", records=[], derived_summary=compact(snapshot))
        body = dict(input=[dict(role="user", content=compact(projection))], tools=[dict(name="read_evidence")])
        self.assertTrue(present(body, "availability")["tools"])
        body["input"].append(dict(type="function_call_output", output=compact(rows[0])))
        self.assertEqual(observations(body), ({"tested.txt"}, {}))
        self.assertFalse(present(body, "availability")["tools"])
        self.assertEqual(len(body["tools"]), 1)
        for raw in (rows[1:], rows+[
                dict(status="ok", output=compact(dict(path="gate.txt", content="gate=PAUSED\n", offset=0,
                                                      bytes=12, more=False)))],
                rows[:-1]+[dict(status="ok", output=compact(dict(json.loads(rows[-1]["output"]), more=True)))],
                rows[:-1]+[dict(rows[-1], status="failed")]):
            with self.assertRaises(ValueError):
                view("release", None, raw)


BINARY = None

if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        BINARY = sys.argv.pop(1)
    unittest.main()
