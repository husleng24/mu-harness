"""Offline checks for the Harbor reader bridge. No task environment or weights required."""
import json
import unittest
from unittest.mock import Mock

from local_agent import CONTEXT, GENERATION, MODEL, feedback, predict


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
        for i, args in enumerate((dict(path="private", offset=0), dict(offset=0, path="private"),
                                  dict(path="private", offset=6))):
            payload = json.dumps(dict(name="read_file", arguments=args))
            self.model.return_value = dict(choices=[dict(text=f"<tool_call>{payload}</tool_call>", finish_reason="stop")],
                                           usage=dict(completion_tokens=4))
            response, row = predict((self.model, MODEL, self.template), self.packet, i, seen)
            self.assertEqual(row["repeated"], int(i == 1))
            self.assertTrue(response["choices"][0]["message"]["tool_calls"])
            body = dict(status="ok", output=json.dumps(dict(bytes=7, more=True, content="private")))
            feedback([dict(role="tool", content=json.dumps(body))], row)
            self.assertEqual(row["read"], {"bytes": 7, "more": True})
            self.assertNotIn("private", json.dumps(row))

    def test_scan_diagnostics_exclude_content_in_both_views(self):
        output = dict(matches=[dict(path="sample")], scanned=25, skipped=1, complete=False,
                      first_gap=dict(reason="file_limit", path="large"))
        obs = dict(kind="observation", status="ok", output=json.dumps(output))
        expected = dict(matches=1, scanned=25, skipped=1, complete=False, reason="file_limit")
        for role, body in [("tool", obs), ("user", dict(records=[obs]))]:
            turn = dict(calls=["search_text"])
            feedback([dict(role=role, content=json.dumps(body))], turn)
            self.assertEqual(turn, dict(calls=["search_text"], statuses=["ok"], scan=expected))
        turn = dict(calls=["search_text"])
        feedback([dict(role="tool", content='{"status":"error","output":"unavailable"}')], turn)
        self.assertIsNone(turn["scan"])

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


if __name__ == "__main__":
    unittest.main()
