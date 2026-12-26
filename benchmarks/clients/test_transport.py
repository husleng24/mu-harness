"""Local framing checks only. No CLI, model, or project action is started."""
import base64
import hashlib
import io
import unittest
from guest import Control
from preflight import verify


def chat():
    return dict(model="r41-control", stream=True, messages=[dict(role="user", content="fixture")],
                tools=[dict(type="function", function=dict(name="bash"))])


def responses():
    return dict(model="r41-control", stream=True, input=[dict(type="message", role="user", content="fixture")],
                tools=[dict(type="function", name="exec_command")])


class Transport(unittest.TestCase):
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
