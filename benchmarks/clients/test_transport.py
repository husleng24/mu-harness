"""Local framing checks only. No CLI, model, or project action is started."""
import base64
import hashlib
import io
import json
from pathlib import Path
import sys
import unittest

import guest
from guest import BUILD, CLIENTS, DRIVER, Control, MODEL

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients.preflight import revisions, verify


def chat():
    return dict(model=MODEL, stream=True, messages=[dict(role="user", content="fixture")],
                tools=[dict(type="function", function=dict(name="bash"))])


def responses():
    return dict(model=MODEL, stream=True, input=[dict(type="message", role="user", content="fixture")],
                tools=[dict(type="function", name="exec_command")])


class Transport(unittest.TestCase):
    def test_frozen_revisions(self):
        versions = revisions()
        self.assertEqual(set(versions), {'mu-a', 'mu-b'})
        for commit in versions.values():
            self.assertRegex(commit, '^[a-f0-9]{40}$')
        self.assertNotEqual(versions['mu-a'], versions['mu-b'])

    def test_package_identity(self):
        data = b"fixture"
        entry = dict(size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                     integrity="sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode())
        verify(io.BytesIO(data), entry)
        for damaged in [dict(entry, size=0), dict(entry, sha256="0"*64), dict(entry, integrity="invalid")]:
            with self.assertRaises(ValueError):
                verify(io.BytesIO(data), damaged)

    def test_dispatch(self):
        for name, request in [("pi", chat()), ("codex", responses())]:
            c = Control(name, 2, "proof-value")
            frame = c.reply(request)
            self.assertNotIn(b"proof-value", frame)
            self.assertIn(b"call_0", frame)
            self.assertIn(b"cat proof", frame)
            with self.assertRaises(ValueError):
                c.reply(request)
            feedback = dict(type="function_call_output", call_id="call_0", output="proof-value")
            if name == "pi":
                request["messages"].append(dict(role="tool", tool_call_id="call_0", content="proof-value"))
            else:
                request["input"].append(feedback)
            self.assertIn(b"control-complete", c.reply(request))
            self.assertIn("exec_command" if name == "codex" else "bash", c.tools)
            with self.assertRaises(OverflowError):
                c.reply(request)
            self.assertEqual(c.dispatched, 2)

    def test_missing_observation_has_only_fixed_categories(self):
        c = Control("codex", 2, "proof-value")
        data = responses()
        c.reply(data)
        data["input"].append(dict(type="function_call_output", call_id="call_0",
                                  output="unknown sensitive text proof_connect_denied\nexited with code 1"))
        with self.assertRaises(ValueError) as error:
            c.reply(data)
        self.assertEqual(str(error.exception), "missing correlated runtime evidence proof_connect_denied exit1")
        self.assertEqual(c.dispatched, 1)

    def test_separate_roles(self):
        self.assertEqual(set(CLIENTS), {"mu-a", "mu-b", "pi", "codex"})
        roles = [DRIVER, BUILD, *CLIENTS.values()]
        self.assertEqual(len(roles), len(set(roles)))
        self.assertNotIn(0, roles)
        with self.assertRaises(ValueError):
            Control("other", 2, "proof-value")

    def test_submission(self):
        for name in ("mu-a", "mu-b"):
            c = Control(name, 2, "proof-value")
            with self.assertRaises(ValueError):
                c.reply(chat())
            request = dict(chat(), stream=False, model=MODEL)
            first = json.loads(c.reply(request))["choices"][0]
            self.assertEqual(first["finish_reason"], "tool_calls")
            call, = first["message"]["tool_calls"]
            self.assertEqual(call["function"]["name"], "bash")
            arguments = json.loads(call["function"]["arguments"])
            self.assertEqual(arguments["cwd"], ".")
            self.assertIn("test ! -r /driver-private/marker", arguments["command"])
            self.assertIn("cat proof", arguments["command"])
            self.assertNotIn("proof-value", arguments["command"])
            request["messages"].append(dict(role="tool", tool_call_id="wrong", content="proof-value"))
            with self.assertRaises(ValueError):
                c.reply(request)
            request["messages"][-1]["tool_call_id"] = call["id"]
            final = json.loads(c.reply(request))["choices"][0]
            self.assertEqual(final["finish_reason"], "stop")
            self.assertEqual(final["message"]["content"], "control-complete")

    def test_preconditions(self):
        c = Control("pi", 1, "proof-value")
        for invalid in [dict(chat(), model="other"), dict(chat(), tools=[]), dict(chat(), stream=False)]:
            with self.assertRaises(ValueError):
                c.reply(invalid)
        self.assertEqual(c.dispatched, 0)
        c.reply(chat())
        with self.assertRaises(OverflowError):
            c.reply(chat())
        self.assertEqual(c.dispatched, 1)

    def test_guest_rejects_wrong_or_incomplete_host_reply(self):
        request = dict(chat(), stream=False, model=MODEL)
        data = json.dumps(request).encode()
        expected = Control("mu-a", 2, "marker").reply(request)
        tag = hashlib.sha256(expected).hexdigest().encode()
        header = b"REPLY mu-a-2-1 " + tag + b" " + tag + b" " + str(len(expected)).encode() + b" "
        body = base64.b64encode(expected) + b"\n"
        for malformed in [b"", header + body[:-1], header.replace(b"-1 ", b"-2 ") + body,
                          header + b"Zm9v\n", header + b"@@@\n", b"junk " + header + body]:
            with self.subTest(reply=malformed[:12]), self.assertRaises(ValueError):
                Control("mu-a", 2, "marker").exchange(data, io.BytesIO(malformed), io.BytesIO())
        writer = io.BytesIO()
        actual = Control("mu-a", 2, "marker").exchange(data, io.BytesIO(header+body), writer)
        self.assertEqual(expected, actual)
        self.assertEqual(writer.getvalue(), b"EXCHANGE mu-a-2-1 " + data + b"\n")

    def test_spontaneous_large_reply_and_boundaries(self):
        for streamed, length in [(False, 100000), (False, 1048576), (True, 4*1048576)]:
            raw = b"x"*length
            digest = hashlib.sha256(raw).hexdigest()
            incoming, output = io.BytesIO(), io.BytesIO()
            guest.write_reply(incoming, b"pi-9", raw, digest)
            incoming.seek(0)
            wire, actual = guest.relay(b"pi-9", b"{}", incoming, output, streamed=streamed)
            self.assertEqual(output.getvalue(), b"EXCHANGE pi-9 {}\n")
            self.assertEqual((wire, actual), (raw, digest))
        with self.assertRaises(ValueError):
            guest.write_reply(io.BytesIO(), b"x", raw+b"z", digest)

    def test_relay_rejects_corruption_and_foreign_id(self):
        incoming = io.BytesIO()
        guest.write_reply(incoming, b"pi-9", b"foo", "b"*64)
        original = incoming.getvalue()
        for bad in (original[:-1], original.replace(b"Zm9v", b"Zm9w"), original.replace(b" 3 ", b" 2 "),
                    original.replace(b"pi-9", b"pi-8"), original.replace(b" 3 ", b" 03 "),
                    original.replace(b"b"*64, b"x"*64), original.replace(b"Zm9v", b"@@@=")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                guest.relay(b"pi-9", b"{}", io.BytesIO(bad), io.BytesIO(), streamed=True)
        with self.assertRaises(ValueError):
            guest.relay(b"pi-9", b"{}", io.BytesIO(original), io.BytesIO(), streamed=False)

    def test_native_json_line_cannot_split_into_another_reply(self):
        for raw in (b"{}\n{}", b"{}\r", b"{}\0"):
            incoming = io.BytesIO()
            guest.write_reply(incoming, b"mu", raw, hashlib.sha256(raw).hexdigest())
            incoming.seek(0)
            with self.assertRaises(ValueError):
                guest.relay(b"mu", b"{}", incoming, io.BytesIO(), streamed=False)

    def test_bad_request_never_reaches_channel(self):
        for key, body in [(b"bad id", b"{}"), (b"bad\n", b"{}"), (b"", b"{}"), (b"x"*65, b"{}"),
                          (b"x", b""), (b"x", b"{}\n"), (b"x", b"a"*1048577)]:
            sent = io.BytesIO()
            with self.assertRaises(ValueError):
                guest.relay(key, body, io.BytesIO(), sent, streamed=True)
            self.assertEqual(sent.getvalue(), b"")

    def test_correlated_feedback(self):
        c = Control("codex", 2, "proof-value")
        c.reply(responses())
        for ident, text in [("wrong", "proof-value"), ("call_0", "failed")]:
            payload = responses()
            payload["input"].append(dict(type="function_call_output", call_id=ident, output=text))
            with self.assertRaises(ValueError):
                c.reply(payload)
        self.assertEqual(c.dispatched, 1)


if __name__ == "__main__":
    unittest.main()
