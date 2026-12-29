"""Generate a synthetic offline transcript in memory. No guest or external client."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guest
import ledger
import runner_client
from clients import preflight
from goal.test_cli_request import pi, codex, wire
from test_ledger import request
from check_receipts import check

v = ledger.v


def fixture():
    proof = 'proof-value'
    with tempfile.TemporaryDirectory() as tmp:
        sim = ledger.Simulation(Path(tmp), proof)
        for name, limit, n in ledger.SEQUENCE:
            if name not in guest.ENTRY:
                body = request(n == 2)
            elif name == 'pi':
                packet = pi()
                if n == 2:
                    call = v.parse(guest.chat_reply('bash', name))['choices'][0]['message']
                    packet['messages'] += [call, dict(role='tool', tool_call_id='call_0', content=proof)]
                body = wire(packet)
            else:
                packet = codex()
                if n == 2:
                    call, = v.parse(guest.responses_reply('exec_command'))['output']
                    packet['input'] += [call, dict(type='function_call_output', call_id='call_0', output=proof)]
                body = wire(packet)
            sim.exchange(f'{name}-{limit}-{n}'.encode(), body)
        return sim.finish()


def controls():
    versions = dict(preflight.revisions(), pi='1.12.0', codex='codex-cli 0.180.0')
    tools = dict(pi=['bash', 'edit', 'read', 'write'], codex=['exec_command', 'write_stdin'])
    for name, uid in guest.CLIENTS.items():
        for limit in (2, 1):
            http = name in guest.ENTRY
            ok = limit == 2
            config = name if http else name+str(limit)
            yield dict(client=name, client_uid=uid, version=versions[name], model=guest.MODEL,
                       config_sha256=v.sha(config.encode()), driver_uid=guest.DRIVER, limit=limit,
                       endpoint=guest.Control(name, limit, '').endpoint, transport='local_fixture',
                       dispatched=limit, feedback=ok, complete=ok, elapsed_ms=37, passed=True,
                       refused=int(http and not ok), client_exit=0 if ok else 1 if http else 3,
                       native_budget=not http and not ok,
                       tools=tools.get(name, ['apply_edits', 'bash', 'read_file', 'read_job', 'write_file']))


class Receipts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = fixture()

    def setUp(self):
        self.head = ['SOURCE unrelated prefix', 'HOST_GUEST x86_64 tcg',
                     'Linux (none) example #1 SMP x86_64 GNU/Linux', '1: lo: <UP>', '  link/loopback',
                     'BUILD mu-a '+v.sha(b'A'), 'BUILD mu-b '+v.sha(b'B')]
        self.rows = list(controls())
        self.tail = ['memory.peak', '123456', 'pids.peak', '9', 'cpu.stat', 'usage_usec 250',
                     'user_usec 150', 'system_usec 100', 'cgroup.events', 'populated 0', 'frozen 0',
                     'GUEST_EXIT=0', 'HOST_ELAPSED_MS 10000']
        self.data = copy.deepcopy(self.book)

    def lines(self):
        return self.head + ['CONTROL '+guest.compact(c) for c in self.rows] + self.tail + [
            'LEDGER '+guest.compact(self.data)]

    def test_public_receipt_requires_matching_sources_and_kvm(self):
        versions = preflight.revisions()
        lock = {name: dict(commit=rev, count=5, digest=v.object_digest(name)) for name, rev in versions.items()}
        prefix = [f"SOURCE {name} {entry['commit']} {entry['count']} {entry['digest']}"
                  for name, entry in lock.items()]
        prefix += ["INITRD "+v.sha(b"kernel"), "FILES 1764 "+v.sha(b"installed")]
        prefix += ["ENTRY "+name+" "+v.object_digest(name)
                   for name in ("clients/bin/node", "clients/codex/bin/codex", "clients/pi/dist/bundle/cli.js")]
        with tempfile.TemporaryDirectory() as tmp, patch.object(runner_client, "HERE", Path(tmp)):
            (Path(tmp)/"sources.json").write_text(v.canonical(lock))
            raw = "\n".join(prefix + self.lines()[1:]).encode()
            with self.assertRaises(ValueError):
                runner_client.receipt(raw)
            raw = raw.replace(b"x86_64 tcg", b"x86_64 kvm")
            result = runner_client.receipt(raw)
            self.assertEqual(result["log_sha256"], v.sha(raw))
            self.assertEqual(result["model_requests"], 0)
            self.assertEqual(result["sources"], lock)
            for bad in (raw.replace(b"SOURCE mu-a", b"SOURCE other"), raw.replace(b"1764", b"1763"),
                        raw.replace(b"ENTRY clients/bin/node", b"ENTRY different"), raw+b"\nCONTROL_ERROR bad"):
                with self.assertRaises(ValueError):
                    runner_client.receipt(bad)

    def test_full_run_both_architectures(self):
        for arch, backend in [('x86_64', 'tcg'), ('x86_64', 'kvm'), ('aarch64', 'kvm'), ('aarch64', 'hvf')]:
            self.head[1:3] = [f'HOST_GUEST {arch} {backend}', f'Linux (none) test #1 SMP {arch} GNU/Linux']
            result = check(iter(self.lines()), arch)
            self.assertEqual((result['arch'], result['accelerator']), (arch, backend))
            self.assertEqual(result['controls'], self.rows)
            self.assertEqual(result['offline_ledger'], self.book)
            self.assertEqual(result['final_populated'], 0)
            self.assertNotIn('unrelated prefix', str(result))
        self.head.pop(1)
        self.tail.pop()
        self.assertIsNone(check(self.lines(), 'aarch64')['accelerator'])

    def test_expected_platform_and_order(self):
        lines = self.lines()
        for arch in ('arm', 'aarch64'):
            with self.assertRaises(ValueError):
                check(lines, arch)
        for i, replacement in [(1, 'HOST_GUEST x86_64 hvf'), (2, 'Linux example aarch64 GNU/Linux'),
                               (5, 'BUILD mu-a short'), (6, self.head[5]), (7, lines[8])]:
            with self.subTest(line=i), self.assertRaises(ValueError):
                check(lines[:i]+[replacement]+lines[i+1:], 'x86_64')
        for i in [1, 2, 5, 6, 8, 13, 14, -2, -1]:
            with self.assertRaises(ValueError):
                check(lines[:i]+lines[i+1:] if i != -1 else lines[:-1], 'x86_64')
            with self.assertRaises(ValueError):
                check(lines[:i]+[lines[i]]+lines[i:], 'x86_64')

    def test_control_identity_and_outcome(self):
        for ix, change in [(0, dict(model='other')), (1, dict(native_budget=False)), (3, dict(client_exit=0)),
                           (4, dict(version='other')), (2, dict(config_sha256='short')), (4, dict(driver_uid=0)),
                           (6, dict(client_uid=1003)), (7, dict(refused=True)), (3, dict(feedback=True)),
                           (6, dict(tools=['shell'])), (5, dict(dispatched=2)), (1, dict(complete=True)),
                           (7, dict(endpoint='/chat')), (0, dict(passed=False)), (3, dict(elapsed_ms=-1)),
                           (1, dict(elapsed_ms=ledger.CONTROL_SECONDS*1000)),
                           (4, dict(config_sha256=v.sha(b'drift'))), (1, dict(extra='private'))]:
            saved = self.rows[ix]
            self.rows[ix] = dict(saved, **change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                check(self.lines(), 'x86_64')
            self.rows[ix] = saved

    def test_teardown_and_errors(self):
        for index, value in [(1, '0'), (3, '-1'), (5, 'usage_usec 0'), (9, 'populated 1'),
                             (10, 'frozen 1'), (11, 'GUEST_EXIT=1'), (12, f'HOST_ELAPSED_MS {ledger.CONTROL_SECONDS*1000}')]:
            old = self.tail[index]
            self.tail[index] = value
            with self.assertRaises(ValueError):
                check(self.lines(), 'x86_64')
            self.tail[index] = old
        for line in ('CONTROL_ERROR client timed out', 'DIAGNOSTIC failed', 'GUEST_EXIT=1', 'LEDGER {}',
                     'EXCHANGE private', 'CONTROL {"a":1,"a":2}', 'CONTROL []', 'CONTROL null', 1):
            with self.assertRaises(ValueError) as caught:
                check(self.lines()+[line], 'x86_64')
            self.assertNotIn('private', str(caught.exception))

    def test_settlement_recomputed_even_with_updated_digest(self):
        for change in (dict(id='bad'), dict(model='wrong'), dict(reserved=1), dict(charged=0),
                       dict(input=11, miss=9), dict(settled=1), dict(max_input=1),
                       dict(reserved_ms=0), dict(settled_ms=10**16), dict(payload='private')):
            self.data = copy.deepcopy(self.book)
            self.data['events'][3].update(change)
            self.data['meter_sha256'] = v.meter_digest(self.data['events'])
            with self.subTest(change=change), self.assertRaises(ValueError):
                check(self.lines(), 'x86_64')
        for change in (dict(synthetic=False), dict(pending=1), dict(settled=1), dict(external_inference=True),
                       dict(simulated_units=0), dict(meter_sha256='0'*64), dict(receipts=[]), dict(events=[])):
            self.data = dict(self.book, **change)
            with self.assertRaises(ValueError):
                check(self.lines(), 'x86_64')

    def test_receipt_binds_actual_fixture_reply_and_client_stream(self):
        for index, change in [(0, dict(client_sha256='a'*64)), (6, dict(client_sha256='invalid')),
                              (7, dict(id='pi-2-1')), (9, dict(protocol='chat')),
                              (10, dict(wire_sha256='b'*64)), (1, dict(reply_sha256='f'*64)),
                              (4, dict(request_sha256='f'*64)), (11, dict(provider_data='private'))]:
            self.data = copy.deepcopy(self.book)
            self.data['receipts'][index].update(change)
            with self.assertRaises(ValueError):
                check(self.lines(), 'x86_64')

    def test_consistent_repricing_cannot_change_the_fixture(self):
        event = self.data['events'][0]
        rate = v.parse(ledger.meter.APPROVAL.read_bytes())['rates']['output']
        event['output'] += 1
        event['charged'] += rate
        self.data['simulated_units'] += rate
        self.data['meter_sha256'] = v.meter_digest(self.data['events'])
        with self.assertRaises(ValueError):
            check(self.lines(), 'x86_64')

    def test_feedback_cannot_reuse_the_first_request(self):
        first, second = self.data['receipts'][:2]
        for field in ('client_sha256', 'request_sha256'):
            second[field] = first[field]
        with self.assertRaises(ValueError):
            check(self.lines(), 'x86_64')


if __name__ == '__main__':
    unittest.main()
