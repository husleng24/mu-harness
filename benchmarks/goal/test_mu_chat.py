"""No project, account or network. Synthetic native Chat bodies and a private temporary ledger."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import journal, meter
from goal.mu_chat import MuChat
from goal.test_goal import experiment
from goal.test_meter import ALIAS, HOLD, MODEL, POSITION, wire
import verify_goal as v


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


def request():
    tool = dict(name="read_file", description='Read "sample" exactly once.',
                parameters=dict(type="object", properties=dict(path=dict(type="string"))))
    return dict(model=ALIAS, max_tokens=4096, stream=False,
                messages=[dict(role="system", content="Synthetic policy."),
                          dict(role="user", content="读取 sample 并报告结果。")],
                reasoning_effort="high", tools=[dict(type="function", function=tool)], tool_choice="auto")


def response(text=None):
    message = dict(role="assistant", content=text)
    if text is None:
        fn = dict(name="read_file", arguments='{"path":"sample","offset":0,"length":32}')
        message.update(reasoning_content='preserved\\ntext', encrypted_content=None,
                       tool_calls=[dict(id="call_0", type="function", function=fn)])
    choice = dict(index=0, message=message, finish_reason="stop" if text else "tool_calls")
    return dict(id="native_1" if text is None else "native_2", object="chat.completion", model=ALIAS,
                choices=[choice], usage=wire("chat")[1]["usage"])


class Native(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        plan = experiment()
        terms = json.loads(meter.APPROVAL.read_bytes())
        plan['policy'].update({k: terms[k] for k in ('model', 'effort', 'rates', 'reserve_rates',
                                                    'trial_units', 'total_units', 'max_requests')})
        plan['policy'].update(service='DeepSeek', authorization_sha256=v.sha(meter.APPROVAL.read_bytes()),
                              window=dict(start_ms=1000, end_ms=5000))
        plan['plan_sha256'] = v.plan_digest(plan)
        self.book = journal.create(self.folder, plan)
        self.clock = patch("time.time_ns", return_value=1000*1_000_000)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.sends = []
        self.proofs = []
        self.reply = encode(response())
        self.gate = meter.Meter(self.book, POSITION, 'chat', self.approve, self.send)

    def approve(self, position, protocol, rid, outbound):
        stamp = v.sha(outbound)
        self.proofs.append(stamp)
        return dict(position=position, protocol=protocol, id=rid, body_sha256=stamp, plan_sha256=self.book.plan,
                    service='DeepSeek', effort='high', model=MODEL, deadline_ms=4999, input_bound=1048576,
                    authorized=True, isolated=True, grader_ready=True, price_current=True)

    def send(self, protocol, raw, deadline):
        self.assertEqual((protocol, deadline, self.book.status()['reserved']), ('chat', 4999, HOLD))
        self.sends.append(raw)
        return 200, self.reply

    def bind(self):
        return MuChat(self.gate, model=ALIAS, max_tokens=4096)

    def test_two_native_bodies_pass_unchanged(self):
        binding = self.bind()
        packet = request()
        first = encode(packet)
        answer = binding.exchange("first", first)
        self.assertIs(answer, self.reply)
        self.assertIs(self.sends[0], first)
        self.assertEqual(self.book.status()['charged'], 1804)
        assistant = json.loads(answer)['choices'][0]['message']
        call, = assistant['tool_calls']
        # Simulate the exact nested tool text. Native adapter execution is a separate control.
        self.assertEqual(json.loads(call['function']['arguments'])['path'], 'sample')
        observation = dict(status="ok", output=json.dumps(dict(content="changed ü\n"), ensure_ascii=False))
        packet['messages'].extend([assistant, dict(role="tool", tool_call_id=call['id'],
                                                   content=encode(observation).decode())])
        second = encode(packet)
        self.reply = encode(response("changed ü"))
        self.assertIs(binding.exchange("second", second), self.reply)
        self.assertIs(self.sends[1], second)
        self.assertEqual(self.proofs, [v.sha(first), v.sha(second)])
        self.assertEqual(self.book.status()['charged'], 3608)
        self.assertNotIn("sample", v.canonical(self.book.events(POSITION)))

    def test_frozen_selection(self):
        for model, limit in [('local', 4096), (MODEL, 4096), (ALIAS, True), (ALIAS, 0), (ALIAS, 393217)]:
            with self.assertRaises(ValueError):
                MuChat(self.gate, model=model, max_tokens=limit)
        self.gate.protocol = "responses"
        with self.assertRaises(ValueError):
            self.bind()
        self.assertFalse(self.proofs)

    def test_no_repairs_or_field_drops(self):
        packet = request()
        no_effort = request()
        no_effort.pop("reasoning_effort")
        invalid = [encode(no_effort), b'{', bytearray(encode(packet)),
                   b'{"model":"duplicate",' + encode(packet)[1:]]
        for change in (dict(model="local"), dict(stream=True), dict(stream=0), dict(max_tokens=128),
                       dict(max_tokens=4096.0), dict(reasoning_effort="low"), dict(temperature=0.5),
                       dict(thinking=dict(type="enabled")), dict(tool_choice="none"), dict(tools=[]),
                       dict(parallel_tool_calls=False), dict(n=1), dict(tools=[dict(type="unknown")])):
            invalid.append(encode(dict(packet, **change)))
        for role, content in (("user", []), ("developer", "other")):
            invalid.append(encode(dict(packet, messages=packet["messages"]+[dict(role=role, content=content)])))
        for change in (dict(index=False), dict(index=1), dict(extra=None), dict(id=""),
                       dict(function=dict(name="read_file", arguments={}))):
            assistant = response()['choices'][0]['message']
            assistant['tool_calls'][0].update(change)
            invalid.append(encode(dict(packet, messages=packet["messages"]+[assistant])))
        for i, raw in enumerate(invalid):
            binding = self.bind()
            with self.subTest(case=i), self.assertRaises(meter.Stopped):
                binding.exchange("invalid", raw)
            with self.assertRaises(meter.Stopped):
                binding.exchange("retry", encode(packet))
        self.assertFalse(self.proofs)
        self.assertFalse(self.sends)
        self.assertIsNone(self.book.status()['pending'])

    def test_byte_limit_and_preserved_client_tokens(self):
        packet = request()
        packet["max_tokens"] = 16384
        packet['messages'][1]['content'] += 'x' * (262144-len(encode(packet)))
        self.assertEqual(len(encode(packet)), 262144)
        binding = MuChat(self.gate, model=ALIAS, max_tokens=16384)
        binding.exchange("exact", encode(packet))
        packet['messages'][1]['content'] += "x"
        with self.assertRaises(meter.Stopped):
            binding.exchange("over", encode(packet))
        self.assertEqual(len(self.proofs), 1)
        self.assertEqual(len(self.sends), 1)
        self.assertEqual(len(self.sends[0]), 262144)

    def test_native_reply_capacity_after_settlement(self):
        # An in-process test transport can exceed the actual HTTPS reader's cap.
        binding = self.bind()
        reply = dict(response("completed"), padding="")
        reply['padding'] = 'x' * (1048576-len(encode(reply)))
        self.reply = encode(reply)
        self.assertEqual(len(binding.exchange("exact", encode(request()))), 1048576)
        self.reply += b" "
        with self.assertRaisesRegex(meter.Stopped, "reply capacity"):
            binding.exchange("large", encode(request()))
        self.assertEqual(self.book.status()['charged'], 3608)
        with self.assertRaises(meter.Stopped):
            binding.exchange("retry", encode(request()))
        self.assertEqual(len(self.sends), 2)

    def test_incomplete_reply_is_settled_but_not_replayed(self):
        binding = self.bind()
        reply = response()
        reply['choices'][0]['finish_reason'] = 'length'
        self.reply = encode(reply)
        with self.assertRaisesRegex(meter.Stopped, "release"):
            binding.exchange("partial", encode(request()))
        self.assertEqual(self.book.status()['charged'], 1804)
        with self.assertRaises(meter.Stopped):
            binding.exchange("retry", encode(request()))
        self.assertEqual(len(self.sends), 1)


if __name__ == "__main__":
    unittest.main()
