"""Only the host's offline control. No boot, transport, credentials or project actions."""
import io
import json
from pathlib import Path
import tempfile
import unittest

from guest import Control, MODEL, chat_reply, responses_reply, write_reply
from ledger import Simulation
from goal.test_cli_request import pi, codex


def request(feedback=False):
    messages = [dict(role="system", content="test"), dict(role="user", content="fixture")]
    if feedback:
        messages.extend([dict(role="assistant", content=None, tool_calls=[dict(id="call_0", type="function",
                         function=dict(name="bash", arguments="{}"))]),
                         dict(role="tool", tool_call_id="call_0", content="proof-value")])
    return json.dumps(dict(model=MODEL, messages=messages, stream=False,
                           max_tokens=4096, reasoning_effort="high", tool_choice="auto",
                           tools=[dict(type="function", function=dict(name="bash", description="command",
                                       parameters=dict(type="object", properties={})))])).encode()


class SimulationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run = Simulation(Path(tmp.name), "proof-value")

    def via_guest(self, control, key, body):
        wire = self.run.exchange(key, body)
        incoming, request = io.BytesIO(), io.BytesIO()
        write_reply(incoming, key, wire, self.run.receipts[-1]["reply_sha256"])
        incoming.seek(0)
        released = control.exchange(body, incoming, request)
        self.assertEqual(released, wire)
        self.assertEqual(request.getvalue(), b"EXCHANGE " + key + b" " + body + b"\n")
        self.assertEqual(incoming.read(), b"")
        return released

    def test_sequence_and_reconciliation(self):
        for client in ("mu-a", "mu-b"):
            for limit in (2, 1):
                control = Control(client, limit, "proof-value")
                for n in range(1, limit + 1):
                    key = f"{client}-{limit}-{n}".encode()
                    response = self.via_guest(control, key, request(n == 2))
                    choice, = json.loads(response)["choices"]
                    self.assertEqual(choice["finish_reason"], "stop" if n == 2 else "tool_calls")
        self.assertEqual(len(self.run.receipts), 6)
        self.assertIsNone(self.run.book.status()["pending"])
        self.assertNotIn("proof-value", str(self.run.receipts))
        with self.assertRaises(ValueError):
            self.run.finish()
        for name, sample in (("pi", pi), ("codex", codex)):
            for limit in (2, 1):
                control = Control(name, limit, "proof-value")
                packet = sample()
                for n in range(1, limit + 1):
                    if n == 2:
                        if name == "pi":
                            call = json.loads(chat_reply("bash", name))["choices"][0]["message"]
                            packet["messages"].extend([call, dict(role="tool", tool_call_id="call_0",
                                                                  content="proof-value")])
                        else:
                            call, = json.loads(responses_reply("exec_command"))["output"]
                            packet["input"].extend([call, dict(type="function_call_output", call_id="call_0",
                                                               id=None, output="proof-value")])
                    key = f"{name}-{limit}-{n}".encode()
                    response = self.via_guest(control, key, json.dumps(packet).encode())
                    self.assertIn(b"call_0" if n == 1 else b"control-complete", response)
                    self.assertIn(b"data: [DONE]" if name == "pi" else b"event: response.completed", response)
        totals = self.run.finish()
        self.assertEqual(totals["settled"], 12)
        self.assertEqual(totals["pending"], 0)
        self.assertFalse(totals["external_inference"])
        self.assertNotIn("proof-value", str(totals))
        with self.assertRaises(ValueError):
            self.run.exchange(b"mu-a-2-1", request())

    def test_out_of_order_or_duplicate_does_not_start_an_exchange(self):
        for key in (b"mu-a-2-2", b"mu-b-2-1", b"mu-a-3-1", b"pi-2-1"):
            with self.assertRaises(ValueError):
                self.run.exchange(key, request())
        self.run.exchange(b"mu-a-2-1", request())
        with self.assertRaises(ValueError):
            self.run.exchange(b"mu-a-2-1", request())
        self.assertEqual(len(self.run.receipts), 1)
        with self.assertRaises(ValueError):
            self.run.finish()

    def test_missing_observation_stops_release(self):
        self.run.exchange(b"mu-a-2-1", request())
        with self.assertRaises(RuntimeError):
            self.run.exchange(b"mu-a-2-2", request())
        self.assertEqual(len(self.run.receipts), 1)
        with self.assertRaises(ValueError):
            self.run.finish()


if __name__ == "__main__":
    unittest.main()
