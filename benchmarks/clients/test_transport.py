"""Local framing checks only. No CLI, model, or project action is started."""
import base64
import hashlib
import io
import json
from pathlib import Path
import sys
import unittest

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
        header = b"REPLY mu-a-2-1 " + tag + b" "
        body = base64.b64encode(expected) + b"\n"
        for malformed in [b"", header + body[:-1], header.replace(b"-1 ", b"-2 ") + body,
                          header + b"Zm9v\n", header + b"@@@\n", b"junk " + header + body]:
            with self.subTest(reply=malformed[:12]), self.assertRaises(ValueError):
                Control("mu-a", 2, "marker").exchange(data, io.BytesIO(malformed), io.BytesIO())
        writer = io.BytesIO()
        actual = Control("mu-a", 2, "marker").exchange(data, io.BytesIO(header+body), writer)
        self.assertEqual(expected, actual)
        self.assertEqual(writer.getvalue(), b"EXCHANGE mu-a-2-1 " + data + b"\n")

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
