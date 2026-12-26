"""Public SSE contract with synthetic, fully metered reply shapes. No clients or network."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal.streaming import frames
from goal.test_meter import wire


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def chat():
    reply = wire("chat")[1]
    reply.update(id="chat_1", object="chat.completion", created=31)
    choice, = reply["choices"]
    choice.update(index=0)
    choice["message"].update(content="你好\r\ndata: [DONE]\n", reasoning_content="reason", refusal=None)
    return reply


def calls():
    value = chat()
    choice, = value["choices"]
    choice.update(finish_reason="tool_calls")
    choice["message"].update(content=None, tool_calls=[
        dict(id="a", type="function", function=dict(name="read", arguments='  {"n": 2}')),
        dict(id="b", type="function", index=1, function=dict(name="write", arguments='{"m":"ü"}'))])
    return value


def result():
    reply = wire("responses")[1]
    reply.update(id="resp_1", object="response")
    message, = reply["output"]
    message.update(id="msg_1", status="completed", content=[dict(type="output_text", text="结果", annotations=[])])
    return reply


class Streams(unittest.TestCase):
    def pi(self, reply):
        stream = frames("chat", encode(reply))
        first, last, done, end = stream.split(b"\n\n")
        self.assertEqual((done, end), (b"data: [DONE]", b""))
        parts = []
        for event in (first, last):
            self.assertTrue(event.startswith(b"data: "))
            self.assertNotIn(b"\n", event)
            self.assertNotIn(b"\r", event)
            chunk = json.loads(event[6:])
            self.assertEqual((chunk["object"], chunk["model"], chunk["id"], chunk["created"]),
                             ("chat.completion.chunk", "deepseek-flash", "chat_1", 31))
            parts.append(chunk)
        return parts

    def test_pi_two_chunks_preserve_text_then_finish_with_usage(self):
        reply = chat()
        first, last = self.pi(reply)
        self.assertNotIn("usage", first)
        self.assertEqual(first["choices"], [dict(index=0, delta=reply["choices"][0]["message"], finish_reason=None)])
        self.assertEqual(last["choices"], [dict(index=0, delta={}, finish_reason="stop")])
        self.assertEqual(last["usage"], reply["usage"])

    def test_pi_preserves_native_function_text_and_assigns_indexes(self):
        reply = calls()
        first, last = self.pi(reply)
        message = first["choices"][0]["delta"]
        self.assertEqual(message["tool_calls"], [
            dict(id="a", type="function", index=0, function=dict(name="read", arguments='  {"n": 2}')),
            dict(id="b", type="function", index=1, function=dict(name="write", arguments='{"m":"ü"}'))])
        self.assertEqual(last["choices"][0]["finish_reason"], "tool_calls")

    def test_pi_rejects_unsupported_or_incomplete_output(self):
        bad = []
        for change in (dict(finish_reason="length"), dict(index=True), dict(index=1), dict(finish_reason="tool_calls")):
            value = chat()
            value["choices"][0].update(change)
            bad.append(value)
        for change in (dict(content=" \n"), dict(role="user"), dict(content=[]), dict(refusal="no"), dict(audio={})):
            value = chat()
            value["choices"][0]["message"].update(change)
            bad.append(value)
        for change in (dict(id="a"), dict(type="custom"), dict(index=0), dict(index=True),
                       dict(function=dict(name="f", arguments="{")), dict(function=dict(name="f", arguments={}))):
            value = calls()
            value["choices"][0]["message"]["tool_calls"][1].update(change)
            bad.append(value)
        value = calls()
        value["choices"][0]["finish_reason"] = "stop"
        bad.append(value)
        for value in bad:
            with self.assertRaises(ValueError):
                frames("chat", encode(value))

    def codex(self, reply):
        stream = frames("responses", encode(reply))
        events = []
        self.assertTrue(stream.endswith(b"\n\n"))
        for i, record in enumerate(stream[:-2].split(b"\n\n")):
            label, data = record.split(b"\n")
            self.assertTrue(data.startswith(b"data: "))
            packet = json.loads(data[6:])
            self.assertEqual(label, b"event: " + packet["type"].encode())
            self.assertEqual(packet["sequence_number"], i)
            events.append(packet)
        self.assertEqual(events[0]["type"], "response.created")
        self.assertEqual(events[0]["response"], dict(id="resp_1", status="in_progress"))
        self.assertEqual(events[-1]["type"], "response.completed")
        self.assertEqual(events[-1]["response"], reply)
        return events[1:-1]

    def test_codex_reasoning_then_text_and_final_usage(self):
        reply = result()
        reasoning = dict(type="reasoning", id="rs_1", summary=[dict(type="summary_text", text="plan")],
                         content=[dict(type="reasoning_text", text="prior")], encrypted_content="opaque")
        reply["output"].insert(0, reasoning)
        start, done, begin, end = self.codex(reply)
        for index, (added, completed) in enumerate([(start, done), (begin, end)]):
            self.assertEqual((added["type"], added["output_index"]), ("response.output_item.added", index))
            self.assertEqual((completed["type"], completed["output_index"]), ("response.output_item.done", index))
            self.assertEqual(added["item"], dict(reply["output"][index], status="in_progress", content=[]))
            self.assertEqual(completed["item"], reply["output"][index])

    def test_codex_native_calls_keep_item_id_call_id_and_contents(self):
        reply = result()
        reply["output"] = [
            dict(type="function_call", id="fc_1", call_id="ca", status="completed", name="read", arguments=' {"a":1}'),
            dict(type="custom_tool_call", id="ct_1", call_id="cb", status="completed", name="write", input="text\n")]
        start, done, begin, end = self.codex(reply)
        self.assertEqual(start["item"], dict(reply["output"][0], arguments="", status="in_progress"))
        self.assertEqual(begin["item"], dict(reply["output"][1], input="", status="in_progress"))
        self.assertEqual([done["item"], end["item"]], reply["output"])

    def test_codex_rejects_unsupported_incomplete_and_duplicate_items(self):
        reply = result()
        message, = reply["output"]
        reason = dict(type="reasoning", id="r1", summary=[])
        function = dict(type="function_call", id="f1", call_id="c1", name="f", status="completed", arguments="{}")
        for items in ([], [reason], [message, message], [function, dict(function, id="f2")],
                      [message, dict(reason, status="in_progress")], [dict(message, content=[])],
                      [dict(message, phase="commentary")], [dict(message, role="user")],
                      [dict(message, content=[dict(type="refusal", refusal="no")])],
                      [dict(message, content=[dict(type="image", text="cover")])],
                      [dict(message, content=[dict(type="output_text", text="")])],
                      [dict(message, status="incomplete")], [dict(message, type="unknown")],
                      [dict(function, call_id="")], [dict(function, arguments="[]")],
                      [dict(function, arguments="{")], [dict(function, type="custom_tool_call")],
                      [message, dict(reason, summary=[dict(type="output_text", text="wrong")])],
                      [message, dict(reason, content=[dict(type="reasoning_text", text=5)])],
                      [dict(message, refusal="no")], [dict(message, id="")]):
            with self.assertRaises(ValueError):
                frames("responses", encode(dict(reply, output=items)))
        for change in (dict(status="incomplete"), dict(incomplete_details={"reason": "max_output_tokens"})):
            with self.assertRaises(ValueError):
                frames("responses", encode(dict(reply, **change)))

    def test_bad_envelopes_and_missing_metering_never_form_a_stream(self):
        for protocol, reply in (("chat", chat()), ("responses", result())):
            for patch in (dict(id=None), dict(id=" "), dict(model=""), dict(error="private-contents"),
                          dict(usage={}), dict(object="other"), dict(usage=dict(reply["usage"], total_tokens=0))):
                with self.assertRaises(ValueError) as failure:
                    frames(protocol, encode(dict(reply, **patch)))
                self.assertNotIn("private-contents", str(failure.exception))
            packet = encode(reply)
            for raw in (packet[:-1], b'{"id":"duplicate",' + packet[1:], b"\xff", bytearray(packet)):
                with self.assertRaises(ValueError):
                    frames(protocol, raw)
        with self.assertRaises(ValueError):
            frames("other", encode(chat()))

    def test_exact_input_byte_bound_and_oversize(self):
        for protocol, reply in (("chat", chat()), ("responses", result())):
            raw = encode(reply)
            raw += b" " * (1048576-len(raw))
            self.assertLess(len(frames(protocol, raw)), 4194304)
            with self.assertRaises(ValueError):
                frames(protocol, raw+b" ")

    def test_many_small_items_over_stream_capacity_are_not_truncated(self):
        reply = result()
        reply["output"][:0] = [dict(type="reasoning", id=str(i), summary=[]) for i in range(12000)]
        raw = encode(reply)
        self.assertLess(len(raw), 1048576)
        with self.assertRaises(ValueError):
            frames("responses", raw)

    def test_contradictory_status_or_malformed_text_metadata_stops_framing(self):
        for change in (dict(status="incomplete"), dict(created=False)):
            with self.assertRaises(ValueError):
                frames("chat", encode(dict(chat(), **change)))
        reply = result()
        reply["output"][0]["content"][0]["annotations"] = "missing"
        with self.assertRaises(ValueError):
            frames("responses", encode(reply))


if __name__ == "__main__":
    unittest.main()
