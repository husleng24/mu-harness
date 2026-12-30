"""The private book is always redirected to a new temporary folder. No network transport."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from goal.meter import Stopped
from verify_goal import canonical, meter_digest, object_digest, parse, sha
from . import ledger, service, verify_evidence
from .test_verify import Fixture
from .verify_plan import SERVICE, SERVICE_END


def packet(data):
    return canonical(data).encode()


def body(protocol):
    value = dict(model=SERVICE['api_model'], stream=False)
    if protocol == 'chat':
        value.update(messages=[dict(role='user', content='synthetic task')],
                     reasoning_effort='high', max_tokens=10)
    else:
        value.update(input=[dict(role='user', content='synthetic task')],
                     reasoning=dict(effort='high'), max_output_tokens=10)
    return packet(value)


def reply(protocol):
    value = dict(model=SERVICE['model'])
    if protocol == 'chat':
        value.update(choices=[dict(finish_reason='stop', message=dict(role='assistant'))],
                     usage=dict(prompt_tokens=4, prompt_cache_hit_tokens=2,
                                prompt_cache_miss_tokens=2, completion_tokens=2))
    else:
        value.update(status='completed', output=[{}], usage=dict(input_tokens=4, output_tokens=2,
                     input_tokens_details=dict(cached_tokens=2)))
    return value


class LocalLedger(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / 'private'
        self.enterContext(patch.object(ledger, '_folder', return_value=self.folder))
        self.f = Fixture(self.root)
        self.clock = self.enterContext(patch.object(ledger, '_now', side_effect=lambda: self.f.now))
        self.book = ledger.create(self.root)
        self.revoked = Mock(return_value=False)
        self.sent = Mock(side_effect=self.send)
        self.proof = {}
        self.current_trial = 1

    def send(self, protocol, data, deadline):
        # The durable hold and intent must be visible from another connection before transfer.
        state = ledger.Ledger(self.root).status()
        self.assertEqual((state['reserved'], state['dispatch_intent_ms']), (70, self.f.now))
        return 200, packet(reply(protocol))

    def grant(self, position, protocol, rid, data):
        p = self.f.m['policy']
        result = dict(position=position, id=rid, protocol=protocol, body_sha256=sha(data),
            started_ms=self.f.now, deadline_ms=self.f.now+50, trial=self.current_trial,
            plan_sha256=self.book.plan, authorized=True, price_current=True, grader_ready=True,
            isolated=True, model_verified=True, input_bound=10, scope_sha256=p['scope_sha256'],
            synthetic='/' not in position,
            **SERVICE)
        result.update(self.proof)
        return result

    def meter(self, position='protocol-01', protocol='chat', trial=1):
        return ledger.Meter(self.book, position, protocol, self.grant, self.sent,
                            trial=trial, revoked=self.revoked)

    def probe(self, name='protocol-01', protocol='chat'):
        raw = service.probe(protocol, self.f.m['policy'])
        with patch.dict(self.proof, identity_probe=True, isolated=False, grader_ready=False, model_verified=False):
            answer = self.meter(name, protocol).exchange(name+'-1-req1', raw)
        self.assertEqual(answer, packet(reply(protocol)))
        event, = self.book.events(name)
        self.assertEqual((event['protocol'], event['body_sha256'], event['reply_sha256']),
                         (protocol, sha(raw), sha(answer)))
        return event

    def publish(self, name, protocol='chat'):
        events = [self.probe(name, protocol)]
        self.assertEqual(self.book.status()['open'], (name, 1))
        row = dict(id=name, commit='3'*40, command='example', exit=0, passed=['protocol'],
                   payload='synthetic', task_inputs=False, meter=events, units=12, source='live',
                   meter_sha256=meter_digest(events), plan_sha256=self.book.plan)
        self.f.record(row)
        self.f.save()

    def tamper_probe(self, **changes):
        event, = self.book.events('protocol-01')
        event.update(changes)
        raw = verify_evidence.protocol_log(event)
        (self.f.evidence/'protocol-01.log').write_bytes(raw)
        self.f.change('protocol-01', lambda row: row.update(
            meter=[event], meter_sha256=meter_digest([event]), log_sha256=sha(raw)))

    def test_round_trip_and_close_exactly_once(self):
        for pos, protocol in [('protocol-01', 'chat'), ('protocol-02', 'responses')]:
            self.publish(pos, protocol)
            self.book.close_reviewed()
            with self.assertRaises(ValueError):
                self.book.close_reviewed()
        status = ledger.Ledger(self.root).audit()
        self.assertEqual((status['charged'], status['reserved'], status['remaining']), (24, 0, 99976))
        self.assertEqual(status['history_sha256'], object_digest(self.f.history))
        self.assertNotIn(b'Protocol check.', (self.folder / 'requests.sqlite3').read_bytes())

    def test_exclusive_creation_private_mode(self):
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        db = self.folder / 'requests.sqlite3'
        self.assertEqual(db.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            ledger.create(self.root)
        db.chmod(0o644)
        with self.assertRaises(ValueError):
            self.book.status()
        db.chmod(0o600)
        self.folder.chmod(0o755)
        with self.assertRaises(ValueError):
            self.book.status()

    def test_stops_before_reserved_or_unapproved_operation(self):
        for invalid in (dict(authorized=False), dict(isolated=False), dict(grader_ready=False),
                        dict(price_current=False), dict(model_verified=False), dict(body_sha256='3'*64), dict(trial=2),
                        dict(synthetic=False), dict(scope_sha256='1'*64), dict(input_bound=11),
                        dict(deadline_ms=self.f.now+101), dict(started_ms=self.f.now+1)):
            self.proof = invalid
            with self.subTest(invalid=invalid), self.assertRaises(Stopped):
                self.meter().exchange('safe', body('chat'))
        self.proof = {}
        for pos in ('D01/B', 'T01/Pi', 'protocol-02', 'final'):
            with self.subTest(pos=pos), self.assertRaises(Stopped):
                self.meter(pos).exchange('safe', body('chat'))
        for edit in (dict(model='other'), dict(stream=True), dict(reasoning_effort='low'), dict(max_tokens=11)):
            with self.assertRaises(Stopped):
                self.meter().exchange('safe', packet(dict(parse(body('chat')), **edit)))
        self.sent.assert_not_called()
        self.assertIsNone(self.book.status()['open'])

    def test_late_revocation_stops_active_hold(self):
        self.revoked.side_effect = [False, True]
        with self.assertRaisesRegex(Stopped, 'dispatch'):
            self.meter().exchange('held', body('chat'))
        self.sent.assert_not_called()
        state = ledger.Ledger(self.root).status()
        self.assertEqual((state['reserved'], state['dispatch_intent_ms']), (70, None))
        self.revoked.side_effect = None
        with self.assertRaises(Stopped):
            self.meter().exchange('other', body('chat'))
        self.sent.assert_not_called()
        with self.assertRaises(ValueError):
            self.book.events('protocol-01')

    def test_revocation_after_dispatch_intent(self):
        self.revoked.side_effect = [False, False, True]
        with self.assertRaisesRegex(Stopped, 'dispatch'):
            self.meter().exchange('held', body('chat'))
        self.sent.assert_not_called()
        self.assertIsNotNone(self.book.status()['dispatch_intent_ms'])

    def test_revocation_of_stored_grant(self):
        def revoke():
            self.f.m['revoked_ms'] = self.f.now
            self.f.save()
            return False
        self.revoked.side_effect = revoke
        with self.assertRaises(Stopped):
            self.meter().exchange('r1', body('chat'))
        self.assertIsNone(self.book.status()['open'])
        self.sent.assert_not_called()

    def test_after_send_revocation_keeps_usage(self):
        self.revoked.side_effect = [False, False, False, True]
        with self.assertRaisesRegex(Stopped, 'release'):
            self.meter().exchange('r1', body('chat'))
        self.assertEqual(self.book.status()['charged'], 12)
        self.sent.assert_called_once()

    def test_timeout_and_missing_response_across_processes(self):
        self.sent.side_effect = TimeoutError('private')
        meter = self.meter()
        with self.assertRaisesRegex(Stopped, '^exchange stopped at transport$'):
            meter.exchange('r1', body('chat'))
        with self.assertRaisesRegex(Stopped, 'closed'):
            meter.exchange('r1', body('chat'))
        # Use a fresh interpreter. No inherited objects, sockets, account or model.
        script = """
from pathlib import Path
import sys
from r67_r71 import ledger
root = Path(sys.argv[1])
ledger._folder = lambda: root / 'private'
book = ledger.Ledger(root)
assert book.status()['pending'] == 'r1' and book.status()['reserved'] == 70
try:
    ledger.create(root)
except FileExistsError:
    pass
else:
    raise RuntimeError('duplicate ledger')
"""
        subprocess.run([sys.executable, '-BS', '-c', script, str(self.root)],
                       cwd=Path(__file__).resolve().parents[1], check=True, env={})
        self.sent.assert_called_once()
        with self.assertRaises(ValueError):
            self.book.audit()

    def test_incomplete_reply_charged_once(self):
        rep = reply('chat')
        rep['choices'][0]['finish_reason'] = 'length'
        self.sent.side_effect = lambda *_: (200, packet(rep))
        with self.assertRaisesRegex(Stopped, 'release'):
            self.meter().exchange('r', body('chat'))
        self.assertEqual(self.book.status()['charged'], 12)
        with self.assertRaises(Stopped):
            self.meter().exchange('r', body('chat'))
        self.sent.assert_called_once()

    def test_unknown_usage_keeps_hold(self):
        bad = reply('chat')
        bad['usage']['prompt_cache_miss_tokens'] = 3
        self.sent.side_effect = lambda *_: (200, packet(bad))
        with self.assertRaisesRegex(Stopped, 'usage'):
            self.meter().exchange('r', body('chat'))
        self.assertEqual(self.book.status()['reserved'], 70)

    def test_unexpected_version_consumes_usage_without_release(self):
        raw = packet(dict(reply('chat'), model='unregistered'))
        self.sent.side_effect = lambda *_: (200, raw)
        with self.assertRaisesRegex(Stopped, 'release'):
            self.meter().exchange('wrong', body('chat'))
        event, = self.book.events('protocol-01')
        self.assertEqual((event['charged'], event['model_identity'], event['reply_sha256']),
                         (12, 'mismatch', sha(raw)))
        self.assertEqual(self.book.status()['reserved'], 0)
        self.assertEqual(self.book.status()['open'], ('protocol-01', 1))

    def test_no_second_driver_no_replay(self):
        first = self.meter()
        first.exchange('r1', body('chat'))
        for session, rid in ((self.meter(), 'r2'), (self.meter('protocol-02'), 'r2'), (first, 'r1')):
            with self.assertRaisesRegex(Stopped, 'reservation'):
                session.exchange(rid, body('chat'))
        self.sent.assert_called_once()

    def test_trial_limit_and_reserved_balance(self):
        self.f.advance('D01/B')
        self.publish('protocol-01')
        self.book.close_reviewed()
        session = self.meter('D01/B')
        for i in range(11):
            session.exchange(f'D01-B-1-req{i+1}', body('chat'))
        with self.assertRaisesRegex(Stopped, 'reservation'):
            session.exchange('D01-B-1-req12', body('chat'))
        events = self.book.events('D01/B')
        self.assertEqual((len(events), sum(e['charged'] for e in events)), (11, 132))
        self.assertEqual(self.sent.call_count, 12)
        self.assertEqual(self.book.status()['charged'], 144)
        self.assertNotIn(b'synthetic task', (self.folder / 'requests.sqlite3').read_bytes())

    def test_protocol_limit_includes_all_controls(self):
        for i in range(1, 13):
            pos = f'protocol-{i:02d}'
            self.publish(pos)
            self.book.close_reviewed()
        with self.assertRaisesRegex(Stopped, 'reservation'):
            self.probe('protocol-13')
        self.assertEqual(self.sent.call_count, 12)

    def test_expiry_after_reservation(self):
        self.clock.side_effect = [self.f.now, self.f.now+50]
        with self.assertRaisesRegex(Stopped, 'dispatch'):
            self.meter().exchange('r1', body('chat'))
        self.sent.assert_not_called()
        self.assertEqual(self.book.status()['reserved'], 70)

    def test_service_window_limit(self):
        self.f.now = SERVICE_END-1
        with self.assertRaisesRegex(Stopped, 'reservation'):
            self.meter().exchange('r1', body('chat'))
        self.sent.assert_not_called()

    def test_public_receipt_must_match_private_ledger(self):
        self.publish('protocol-01')
        # Different cache use with the same 12-unit charge and valid probe identity.
        self.tamper_probe(input=5, hit=4, miss=1)
        with self.assertRaisesRegex(ValueError, 'charges differ'):
            self.book.close_reviewed()

    def test_non_probe_bytes_or_request_id_cannot_close_the_protocol(self):
        self.publish('protocol-01')
        for field, value in [('id', 'other'), ('body_sha256', sha(body('chat')))]:
            self.tamper_probe(**{field: value})
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'fixed protocol'):
                self.book.close_reviewed()
            self.assertEqual(self.book.status()['open'], ('protocol-01', 1))
        self.sent.assert_called_once()

    def test_formal_attempt_external_failure_and_replacement(self):
        self._replacement()
        self.assertEqual((self.sent.call_count, self.book.audit()['charged']), (7, 84))

    def test_replacement_probe_rechecks_accounting_in_next_window(self):
        from .verify_plan import SERVICE_START
        start = SERVICE_START + 2000
        self.root = self.root / 'later'
        self.root.mkdir()
        self.f = Fixture(self.root, windows=[dict(start_ms=SERVICE_START, end_ms=start-1000),
                                            dict(start_ms=start, end_ms=SERVICE_END)])
        with patch.object(ledger, '_folder', return_value=self.root / 'private'):
            self.book = ledger.create(self.root)
            self._replacement(renew_at=start)
            self.assertEqual((self.sent.call_count, self.book.audit()['charged']), (8, 96))

    def _replacement(self, *, renew_at=None):
        self.f.advance('D01/B')
        self.publish('protocol-01')
        self.book.close_reviewed()
        self.assertEqual(self.book.audit()['charged'], 12)
        probe, = self.book.events('protocol-01')

        def distinct_replies(*args):
            status, raw = self.send(*args)
            if self.proof.get('identity_probe'):
                return status, raw
            return status, packet(dict(parse(raw), id=f'reply-{self.sent.call_count}'))

        self.sent.side_effect = distinct_replies
        for trial in (1, 2):
            self.current_trial = trial
            session = self.meter('D01/B', trial=trial)
            for n in range(3):
                session.exchange(f'D01-B-{trial}-req{n+1}', body('chat'))
            self.f.trial('D01/B', trial, invalid=trial == 1)
            key = f'D01-B-{trial}'
            def use_receipt(row):
                events = self.book.events('D01/B', trial)
                self.assertNotEqual(events[0]['reply_sha256'], events[-1]['reply_sha256'])
                row.update(meter=events, meter_sha256=meter_digest(events))
                row['identity'] = dict(service_request=probe['id'], **{
                    k: events[-1][k] for k in ('protocol', 'model', 'effort', 'model_identity', 'reply_sha256')})
                if trial == 1:
                    name = key + '-fault.json'
                    proof = parse((self.f.evidence / name).read_bytes())
                    proof['meter_sha256'] = row['meter_sha256']
                    row['fault_sha256'] = self.f.write(name, proof)
                else:
                    name = key + '-trace.json'
                    trace = parse((self.f.evidence / name).read_bytes())
                    for turn, event in zip(trace['turns'], events, strict=True):
                        turn.update(input_sha256=event['body_sha256'], reply_sha256=event['reply_sha256'])
                    row['trace_sha256'] = self.f.write(name, trace)
            self.f.change(key, use_receipt)
            if trial == 2:
                def wrong_reply(row):
                    row['identity']['reply_sha256'] = row['meter'][0]['reply_sha256']
                self.f.change(key, wrong_reply)
                with self.assertRaisesRegex(ValueError, 'different service identity'):
                    self.book.close_reviewed()
                self.assertEqual(self.book.status()['open'], ('D01/B', 2))
                self.f.change(key, use_receipt)
            self.book.close_reviewed()
            if trial == 1:
                self.current_trial = 2
                with self.assertRaises(Stopped):
                    self.meter('D01/B', trial=2).exchange('blocked', body('chat'))
                self.f.m['replacements'].append(dict(position='D01/B', trial=2,
                    plan_sha256=self.book.plan, prior_sha256=self.f.pins[-1]['sha256'],
                    grant_sha256=object_digest('grant'), at_ms=self.f.now,
                    preflight_sha256=object_digest('check'), repair_sha256=object_digest('fix')))
                self.f.save()
                if renew_at:
                    self.current_trial = 1
                    with self.assertRaisesRegex(Stopped, 'reservation'):
                        self.probe('protocol-02')
                    self.f.now = renew_at
                    with self.assertRaisesRegex(Stopped, 'reservation'):
                        self.probe('protocol-02', 'responses')
                    self.assertEqual((self.sent.call_count, self.book.audit()['charged']), (4, 48))
                    self.publish('protocol-02')
                    self.book.close_reviewed()
                    probe, = self.book.events('protocol-02')

    def test_two_process_owners_cannot_both_dispatch(self):
        script = """
from pathlib import Path
import sys
from r67_r71 import ledger
from r67_r71.test_ledger import body, packet, reply, SERVICE
from r67_r71.verify_plan import SERVICE_START
from verify_goal import sha
root = Path(sys.argv[1])
ledger._folder = lambda: root / 'private'
now = SERVICE_START + 100
ledger._now = lambda: now
book = ledger.Ledger(root)
def grant(position, protocol, rid, payload):
    return dict(position=position, protocol=protocol, id=rid, body_sha256=sha(payload),
        plan_sha256=book.plan, scope_sha256=book._storage.policy['scope_sha256'],
        trial=1, deadline_ms=now+40, started_ms=now, authorized=True, isolated=True,
        grader_ready=True, price_current=True, model_verified=True, synthetic=True,
        input_bound=10, **SERVICE)
def synthetic(protocol, data, deadline):
    print('sent')
    return 200, packet(reply(protocol))
meter = ledger.Meter(book, 'protocol-01', 'chat', grant, synthetic, revoked=lambda: False)
input()
try:
    meter.exchange(sys.argv[2], body('chat'))
except ledger.Stopped as exc:
    print(str(exc))
"""
        workers = []
        try:
            for rid in ('one', 'two'):
                workers.append(subprocess.Popen([sys.executable, '-BS', '-c', script, str(self.root), rid],
                    cwd=Path(__file__).resolve().parents[1], stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, text=True, env={}))
            for proc in workers:
                proc.stdin.write('\n')
                proc.stdin.flush()
            outputs = [proc.communicate(timeout=15)[0].strip() for proc in workers]
            self.assertEqual([p.returncode for p in workers], [0, 0])
            self.assertEqual(sorted(outputs), ['exchange stopped at reservation', 'sent'])
            self.assertEqual(self.book.status()['charged'], 12)
        finally:
            for proc in workers:
                if proc.poll() is None:
                    proc.kill()
                proc.communicate()

    def test_altered_consent_after_reservation(self):
        def check():
            if self.revoked.call_count == 2:
                (self.root / 'consent.json').write_text('{}')
            return False
        self.revoked.side_effect = check
        with self.assertRaisesRegex(Stopped, 'dispatch'):
            self.meter().exchange('r', body('chat'))
        self.sent.assert_not_called()
        self.assertEqual(self.book.status()['reserved'], 70)

    def test_closed_receipt_cannot_rewrite_dispatch_timestamp(self):
        self.publish('protocol-01')
        self.book.close_reviewed()
        with self.book._transaction() as db:
            row = parse(db.execute('SELECT event FROM requests').fetchone()[0])
            row['dispatched_ms'] += 1
            db.execute('UPDATE requests SET dispatched_ms=?,event=?', (row['dispatched_ms'], canonical(row)))
        with self.assertRaisesRegex(ValueError, 'charges differ'):
            self.book.audit()
