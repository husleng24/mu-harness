"""Offline checks for the Harbor reader bridge. No task environment or weights required."""
import json
import unittest
from unittest.mock import Mock

from local_agent import CONTEXT, GENERATION, MODEL, feedback, predict
from resume import INITIAL, mismatch, profiles


class ChatTurns(unittest.TestCase):
    def setUp(self):
        self.model = Mock()
        self.model.tokenize.return_value = [1]
        self.template = Mock()
        self.template.render.return_value = "prompt"
        self.packet = dict(model=MODEL, stream=False, max_tokens=16384,
                           tools=[dict(function=dict(name="read_file"))], messages=[])

    def reply(self, text, finish="stop"):
        self.model.return_value = dict(choices=[dict(text=text, finish_reason=finish)],
                                       usage=dict(completion_tokens=4))
        return predict((self.model, MODEL, self.template), self.packet, 1)

    def test_tool_only_round_trip(self):
        args = dict(path="index", offset=0, length=64)
        command = json.dumps(dict(name="read_file", arguments=args))
        response, row = self.reply(f"<tool_call>{command}</tool_call>")
        self.assertEqual(row["calls"], ["read_file"])
        message = response["choices"][0]["message"]
        self.assertIsNone(message["content"])
        call, = message["tool_calls"]
        self.assertEqual(json.loads(call["function"]["arguments"]), args)
        tool = dict(role="tool", tool_call_id=call["id"], content='{"status":"ok"}')
        self.packet["messages"] = [message, tool]
        self.reply("finished")
        previous, result = self.template.render.call_args.kwargs["messages"]
        self.assertEqual(previous["content"], "")
        self.assertEqual(previous["tool_calls"][0]["function"]["arguments"], args)
        self.assertEqual(result["content"], '{"status":"ok"}')

    def test_incomplete_batches_are_not_forwarded(self):
        for text, reason, expected in [("<tool_call>{", "stop", "invalid_response"),
                                       ("partial", "length", "generation_limit")]:
            response, row = self.reply(text, reason)
            self.assertIsNone(response)
            self.assertEqual(row["stop"], expected)
        self.assertEqual(self.model.call_count, 2)

    def test_limit_reports_only_delimiters_and_never_executes_a_prefix(self):
        for text, opened, closed, fenced in [
            ("private", 0, 0, False),
            ("```python\nprivate", 0, 0, True),
            ('<tool_call>{"name":"read_file","arguments":{}}</tool_call><tool_call>private', 2, 1, False),
        ]:
            response, row = self.reply(text, "length")
            self.assertIsNone(response)
            self.assertEqual(row["stop"], "generation_limit")
            self.assertEqual(row["delimiters"], dict(opened=opened, closed=closed, fenced=fenced))
            self.assertNotIn("calls", row)
            self.assertNotIn("private", json.dumps(row))
        self.assertEqual(self.model.call_count, 3)

    def test_qwen_visible_progress_and_calls_round_trip_together(self):
        progress = "I will inspect both files."
        calls = [dict(name="read_file", arguments=dict(path=path, offset=0, length=64))
                 for path in ("first", "second")]
        reply = progress + "".join(f"\n<tool_call>\n{json.dumps(c)}\n</tool_call>" for c in calls)
        response, row = self.reply(reply)
        self.assertIsNotNone(response)
        message = response["choices"][0]["message"]
        self.assertEqual(message["content"], progress)
        self.assertEqual([c["id"] for c in message["tool_calls"]], ["c1_0", "c1_1"])
        self.assertEqual(row["calls"], ["read_file", "read_file"])
        self.assertNotIn(progress, json.dumps(row))
        self.packet["messages"] = [message] + [dict(role="tool", tool_call_id=c["id"], content="ok")
                                                for c in message["tool_calls"]]
        self.reply("done")
        previous = self.template.render.call_args.kwargs["messages"][0]
        self.assertEqual(previous["content"], progress)
        self.assertEqual([c["function"] for c in previous["tool_calls"]], calls)

    def test_qwen_prefix_never_hides_a_broken_batch(self):
        call = '\n<tool_call>\n{"name":"read_file","arguments":{}}\n</tool_call>'
        for text in ("before" + call + " after", "before" + call + "\n<tool_call>\n{",
                     "before" + call + "\n<tool_call>\n{}\n</tool_call>",
                     "before" + call + "\n<tool_call>\n{bad}\n</tool_call>",
                     "before" + call + '\n<tool_call>\n{"name":"x","arguments":{"x":1,"x":2}}\n</tool_call>',
                     "before" + call + " text" + call, "<think>hidden</think>" + call,
                     "before <tool_call>bad" + call, "```example" + call):
            with self.subTest(text=text):
                response, row = self.reply(text)
                self.assertIsNone(response)
                self.assertEqual(row["stop"], "invalid_response")
                self.assertNotIn("calls", row)

    def test_rejected_output_has_only_a_category(self):
        call = '<tool_call>{"name":"read_file","arguments":{"path":"private"}}</tool_call>'
        for text, issue in [("summary\n" + call, "text_before_calls"), (call + " summary", "mixed_or_incomplete"),
                            (call + "<tool_call>", "mixed_or_incomplete"), ("<tool_call>{", "tags"),
                            (call + "<tool_call>{</tool_call>", "json_syntax"),
                            (call + '<tool_call>{"key":0,"key":0}</tool_call>', "payload")]:
            response, row = self.reply(text)
            self.assertIsNone(response)
            self.assertEqual(row["issue"], issue)
            self.assertNotIn("private", json.dumps(row))

    def test_repeated_proposals_and_read_size_without_arguments(self):
        seen = set()
        previous = None
        for i, args in enumerate((dict(path="private", offset=0), dict(offset=0, path="private"),
                                  dict(path="private", offset=7))):
            payload = json.dumps(dict(name="read_file", arguments=args))
            self.model.return_value = dict(choices=[dict(text=f"<tool_call>{payload}</tool_call>", finish_reason="stop")],
                                           usage=dict(completion_tokens=4))
            response, row = predict((self.model, MODEL, self.template), self.packet, i, seen)
            self.assertEqual(row["repeated"], int(i == 1))
            self.assertTrue(response["choices"][0]["message"]["tool_calls"])
            body = dict(status="ok", output=json.dumps(dict(**args, bytes=7, more=i < 2, content="private")))
            previous = feedback([dict(role="tool", content=json.dumps(body))], row, previous)
            expected = dict(bytes=7, more=i < 2)
            if i:
                expected["continued"] = i == 2
            self.assertEqual(row["read"], expected)
            self.assertNotIn("private", json.dumps(row))
        self.assertIsNone(previous)

    def test_search_scope_without_private_pattern_or_query(self):
        self.packet["tools"].append(dict(function=dict(name="search_text")))
        for pattern in ("*", "private*", None):
            args = dict(query="private", directory=".")
            if pattern:
                args["file_pattern"] = pattern
            call = json.dumps(dict(name="search_text", arguments=args))
            response, row = self.reply(f"<tool_call>{call}</tool_call>")
            self.assertEqual(row.get("filtered"), None if pattern is None else pattern != "*")
            self.assertNotIn("private", json.dumps(row))
            sent, = response["choices"][0]["message"]["tool_calls"]
            self.assertEqual(json.loads(sent["function"]["arguments"]), args)

    def test_lookups_compare_the_current_view_without_recording_arguments(self):
        view = dict(kind="mu_decision", source_revision=23, events=[dict(record=2, detail="private")],
                    states=[dict(record=5)])
        packet = json.dumps(dict(derived_summary=json.dumps(view), records=[]))
        self.packet["messages"] = [dict(role="user", content='{"task":"private"}'),
                                   dict(role="user", content=packet), dict(role="tool", content="private")]
        self.packet["tools"].append(dict(function=dict(name="read_evidence")))
        for rev, record, expected in [(23, 2, "listed"), (23, 5, "listed"), (20, 2, "other_revision"),
                                      (23, 3, "unlisted"), (23, True, "non_integer"), ("private", 2, "non_integer")]:
            args = dict(source_revision=rev, record=record)
            call = json.dumps(dict(name="read_evidence", arguments=args))
            response, row = self.reply(f"<tool_call>{call}</tool_call>")
            self.assertEqual(row["reference"], expected)
            self.assertNotIn("private", json.dumps(row))
            self.assertNotIn("source_revision", json.dumps(row))
            sent, = response["choices"][0]["message"]["tool_calls"]
            self.assertEqual(json.loads(sent["function"]["arguments"]), args)
        _, batch = self.reply(f"<tool_call>{call}</tool_call>\n<tool_call>{call}</tool_call>")
        self.assertEqual(batch["calls"], ["read_evidence", "read_evidence"])
        self.assertNotIn("reference", batch)

    def test_scan_diagnostics_exclude_content_in_both_views(self):
        output = dict(matches=[dict(path="sample")], scanned=25, skipped=1, complete=False,
                      node_modules_pruned=2, first_gap=dict(reason="file_limit", path="large"))
        obs = dict(kind="observation", status="ok", output=json.dumps(output))
        expected = dict(matches=1, scanned=25, skipped=1, complete=False, reason="file_limit", node_modules_pruned=2)
        for role, body in [("tool", obs), ("user", dict(records=[obs]))]:
            turn = dict(calls=["search_text"])
            feedback([dict(role=role, content=json.dumps(body))], turn)
            self.assertEqual(turn, dict(calls=["search_text"], statuses=["ok"], scan=expected))
        obs["output"] = json.dumps(dict(output, files_searched=5))
        turn = dict(calls=["search_text"])
        feedback([dict(role="tool", content=json.dumps(obs))], turn)
        self.assertEqual(turn["scan"], dict(expected, files_searched=5))
        turn = dict(calls=["search_text"])
        feedback([dict(role="tool", content='{"status":"error","output":"unavailable"}')], turn)
        self.assertIsNone(turn["scan"])

    def test_failed_mutation_discloses_only_known_codes_and_effect(self):
        for role, tool, error, applied in (("tool", "edit_file", "multiple_matches", False),
                                           ("user", "edit_file", "no_match", False),
                                           ("tool", "write_file", "directory_sync", True),
                                           ("user", "write_file", "replace", None)):
            turn = dict(calls=[tool])
            output = dict(error=error, applied=applied, change=dict(path="private", before_preview="secret"))
            obs = dict(kind="observation", status="error", output=json.dumps(output))
            body = obs if role == "tool" else dict(records=[obs])
            feedback([dict(role=role, content=json.dumps(body))], turn)
            self.assertEqual(turn, dict(calls=[tool], statuses=["error"], mutation=dict(error=error, applied=applied)))
        for output in ("private", '{"error":"private","applied":"secret"}', '{"error":"private","applied":1}'):
            turn = dict(calls=["edit_file"])
            feedback([dict(role="tool", content=json.dumps(dict(status="error", output=output)))], turn)
            self.assertEqual(turn["mutation"], dict(error="other", applied=None))

    def test_multi_call_statuses_only(self):
        turn = dict(calls=["read_evidence", "edit_file"])
        messages = [dict(role="tool", content=json.dumps(dict(status=s, output="private"))) for s in ("ok", "denied")]
        feedback(messages, turn)
        self.assertEqual(turn, dict(calls=["read_evidence", "edit_file"], statuses=["ok", "denied"]))
        with self.assertRaises(ValueError):
            feedback(messages[:1], turn)

    def test_overflow_precedes_generation(self):
        self.model.tokenize.return_value = [1] * (CONTEXT - GENERATION + 1)
        response, row = self.reply("unused")
        self.assertIsNone(response)
        self.assertEqual(row["stop"], "context_limit")
        self.model.assert_not_called()

    def test_inspection_lengths_land_on_the_intended_edit_boundaries(self):
        for count in (6, 75):
            profiles_by_name = dict(profiles(count, True))
            self.assertEqual(profiles_by_name["inline"], "--long")
            self.assertEqual(profiles_by_name["eight"], "--checkpoint")
            trigger, keep = map(int, profiles_by_name["short"].split("=")[1].split(","))
            self.assertEqual((count - trigger) % (trigger + 1 - keep), 0)
            self.assertNotEqual((count - 8) % 7, 0)

    def test_mismatch_categories_dont_grant_partial_credit(self):
        expected = INITIAL.replace("PENDING", "id").encode()
        self.assertEqual(mismatch(INITIAL.encode(), expected), "unchanged")
        self.assertEqual(mismatch(expected + b"\n", expected), "final_newline")
        self.assertEqual(mismatch(expected.replace(b"\n", b"\n\n"), expected), "whitespace")
        self.assertEqual(mismatch(b"release=id\n", expected), "other_lines")
        self.assertEqual(mismatch(b"release=wrong\n", expected), "wrong_release")


if __name__ == "__main__":
    unittest.main()
