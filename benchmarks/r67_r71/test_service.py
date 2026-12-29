"""Synthetic account metadata, exact fixture bytes and a fresh temporary book. No service access."""
from io import BytesIO
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import Mock, patch

from goal import transport
from goal.meter import Stopped
from verify_goal import canonical, meter_digest, sha
from . import ledger, service
from .test_ledger import packet, reply
from .test_verify import Fixture
from .verify_plan import SERVICE


def listing(**fields):
    return dict(object='list', data=[dict(id=SERVICE['api_model'], object='model', **fields)])


def balance(value='2.34'):
    return dict(is_available=True, balance_infos=[dict(currency='CNY', total_balance=value)])


def response(protocol, **fields):
    row = reply(protocol)
    row.update(id='test', object='response' if protocol == 'responses' else 'chat.completion')
    if protocol == 'chat':
        row['choices'][0].update(index=0, message=dict(role='assistant', content='READY'))
    else:
        row['output'] = [dict(id='m1', role='assistant', type='message', status='completed',
                              content=[dict(type='output_text', text='READY')])]
    return packet(dict(row, **fields))


def mu_request(task='sample'):
    tool = dict(type='function', function=dict(name='bash', description='Check the public sample.',
                parameters=dict(type='object')))
    return dict(model='deepseek-flash', stream=False, max_tokens=10, reasoning_effort='high',
                messages=[dict(role='system', content='Public client prompt.'),
                          dict(role='user', content=canonical(dict(task=task, workspace_rules=None)))],
                tool_choice='auto', tools=[tool])


class Service(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.enterContext(patch.object(socket, 'getaddrinfo', side_effect=AssertionError('network forbidden')))
        self.enterContext(patch.object(ledger, '_folder', return_value=root/'private'))
        self.f = Fixture(root)
        self.enterContext(patch.object(ledger, '_now', side_effect=lambda: self.f.now))
        self.enterContext(patch.object(service.time, 'monotonic_ns', return_value=100))
        self.book = ledger.create(root)
        self.policy = self.f.m['policy']
        self.key = 'synthetic-only-token'
        self.data = {'/models': listing(), '/user/balance': balance()}
        self.get = self.enterContext(patch.object(service, '_read_once', side_effect=self.read))
        self.post = self.enterContext(patch.object(transport, 'exchange_once', side_effect=self.send))
        self.approve = Mock(side_effect=lambda pos, seq, data: sha(data))
        self.revoked = Mock(return_value=False)
        self.overrides = {}

    def read(self, path, key, end):
        self.assertEqual(key, self.key)
        return self.data[path]

    def send(self, path, key, data, end):
        status = self.book.status()
        self.assertIsNotNone(status['pending'])
        self.assertEqual(status['reserved'], 70)
        self.assertEqual(status['dispatch_intent_ms'], self.f.now)
        self.assertEqual(key, self.key)
        protocol = {'/chat/completions': 'chat', '/responses': 'responses'}[path]
        return dict(transport._facts('complete'), status=200), response(protocol, **self.overrides)

    def session(self, pos='protocol-01', protocol='chat', **changes):
        now = self.f.now
        observed = {k: self.policy[k] for k in ('model', 'api_model', 'effort', 'rates', 'reserve_rates')}
        observed.update(checked_ms=now, expires_ms=now+100)
        options = dict(key=self.key, started_ms=now, observed=observed, approve_body=self.approve,
                       revoked=self.revoked, protocol=protocol, task=b'sample' if '/' in pos else None)
        return service.DeepSeek(self.book, pos, **dict(options, **changes))

    def probe(self, protocol='chat', pos='protocol-01'):
        endpoint = self.session(pos, protocol)
        self.assertTrue(endpoint.account()['funded'])
        body = service.probe(protocol, self.policy)
        self.assertEqual(endpoint.exchange(1, body), response(protocol, **self.overrides))
        self.assertEqual(self.post.call_args.args[2], body)
        self.assertNotIn(self.key, str(endpoint.receipts))
        return endpoint

    def close(self, name='protocol-01'):
        events = self.book.events(name)
        row = dict(id=name, commit='1'*40, command='synthetic', exit=0, passed=['protocol'],
                   payload='synthetic', task_inputs=False, log_sha256=self.f.write(name+'.log', 'ok'),
                   meter=events, units=sum(e['charged'] for e in events), source='live',
                   meter_sha256=meter_digest(events), plan_sha256=self.book.plan)
        self.f.record(row)
        self.f.save()
        self.book.close_reviewed()

    def formal(self):
        self.probe()
        self.close()
        self.f.advance('D01/B')
        return self.session('D01/B')

    def test_chat_and_responses_bootstrap_require_exact_approved_bytes(self):
        self.overrides['model'] = SERVICE['model'].lower()
        for n, protocol in enumerate(('chat', 'responses'), 1):
            pos = f'protocol-{n:02d}'
            endpoint = self.probe(protocol, pos)
            with self.assertRaises(Stopped):
                endpoint.exchange(2, service.probe(protocol, self.policy))
            self.assertEqual(endpoint.identity['model_identity'], 'version')
            self.close(pos)
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(self.get.call_count, 4)
        self.assertEqual(self.book.audit()['charged'], 24)

    def test_external_client_protocol_conversion_matches_mac_review(self):
        from .native_console import _upstream
        from .test_native import packet as request, control
        for name in ('pi', 'codex'):
            _, body = _upstream(name, packet(request(name)), 4096)
            prefix = service._client_packet(name, body, control.TASK, True, dict(self.policy, max_output=4096))
            self.assertEqual(len(prefix), 64)
            with self.assertRaises(ValueError):
                service._client_packet(name, body, b'another task', True, dict(self.policy, max_output=4096))

    def test_alias_without_a_version_is_settled_then_stopped(self):
        self.overrides['model'] = SERVICE['api_model']
        self.data['/models']['data'].append(dict(id=SERVICE['model'], object='model'))
        with self.assertRaisesRegex(Stopped, 'release'):
            self.probe()
        self.assertEqual(self.book.status()['charged'], 12)
        with self.assertRaises(ValueError):
            self.close()
        self.post.assert_called_once()

    def test_settled_negative_probe_closes_without_admitting_tasks(self):
        from . import protocol, verify
        self.f.advance('D')
        self.f.freeze('D')
        self.f.save()
        self.overrides['model'] = SERVICE['api_model']
        now = self.f.now
        config = {key: self.policy[key] for key in ('model','api_model','effort','rates','reserve_rates')}
        observed = dict(config, checked_ms=now, expires_ms=now+1000)
        with self.assertRaises(Stopped):
            protocol.observe(self.book, 'protocol-01', 'a'*40, key=self.key, protocol='chat',
                             observed=observed, revoked=self.revoked)
        self.assertEqual(self.book.audit()['charged'], 12)
        self.assertIsNone(self.book.status()['open'])
        state = verify.verify(self.f.root)
        self.assertEqual(state['missing'][0], 'unverified service model: chat')
        with self.assertRaises(ValueError):
            verify.next_position(self.f.root, 'D01/B')
        self.assertEqual(self.post.call_count, 1)
        self.overrides.clear()
        self.assertTrue(protocol.observe(self.book, 'protocol-02', 'a'*40, key=self.key, protocol='chat',
                                         observed=observed, revoked=self.revoked))
        self.assertEqual(verify.verify(self.f.root)['missing'][0], 'cal-D01')
        self.assertEqual(self.book.audit()['charged'], 24)

    def test_explicit_alias_to_version_mapping_and_reply_version(self):
        self.overrides['model'] = SERVICE['api_model']
        self.data['/models'] = listing(version='V4.1-Flash-1214')
        self.assertEqual(self.probe().identity['model_identity'], 'mapped')
        self.close()
        self.data['/models'] = listing()
        self.overrides['model_version'] = SERVICE['model']
        endpoint = self.probe('responses', 'protocol-02')
        self.assertEqual(endpoint.identity['model_identity'], 'version')

    def test_conflicting_reply_version_settled_even_when_listing_matched(self):
        self.data['/models'] = listing(version=SERVICE['model'])
        self.overrides.update(model=SERVICE['api_model'], model_version='wrong')
        with self.assertRaisesRegex(Stopped, 'release'):
            self.probe()
        self.assertEqual(self.book.status()['charged'], 12)
        self.assertEqual(self.book.events('protocol-01')[0]['model_identity'], 'mismatch')
        with self.assertRaises(ValueError):
            self.close()

    def test_expired_price_window_or_changed_terms_stops_before_account(self):
        for changes in [dict(model='another'), dict(api_model='other'), dict(rates=dict(hit=2)),
                        dict(checked_ms=self.f.now+1), dict(expires_ms=self.f.now)]:
            obs = dict(self.policy, checked_ms=self.f.now, expires_ms=self.f.now+100)
            with self.assertRaises(ValueError):
                self.session(observed=dict(obs, **changes))
        self.revoked.return_value = True
        with self.assertRaises(ValueError):
            self.session()
        self.get.assert_not_called()
        self.post.assert_not_called()

    def test_missing_control_or_mismatched_protocol_blocks_real_content(self):
        self.f.advance('D01/B')
        for protocol in ('chat', 'responses'):
            with self.assertRaises(ValueError):
                self.session('D01/B', protocol)
        self.get.assert_not_called()
        self.post.assert_not_called()

    def test_account_metadata_does_not_dispatch_or_retry(self):
        for listing_body, funds in [(listing(version='wrong'), balance()), (listing(), balance('0.00000069')),
                                    (listing(), balance('0.000000009')), (listing(), balance('1e20')),
                                    (dict(object='list', data=[]), balance())]:
            self.data.update({'/models': listing_body, '/user/balance': funds})
            session = self.session()
            with self.assertRaises(Stopped):
                session.account()
            before = self.get.call_count
            with self.assertRaises(Stopped):
                session.account()
            self.assertEqual(before, self.get.call_count)
        self.post.assert_not_called()

    def test_protocol_rejects_unregistered_payload_or_missing_body_approval(self):
        for mode in ('unreviewed', 'modified', 'query', 'without_account'):
            session = self.session()
            if mode != 'without_account':
                session.account()
            raw = service.probe('chat', self.policy)
            if mode == 'modified':
                raw += b' '
            if mode == 'query':
                raw = packet(mu_request())
            self.approve.side_effect = lambda *_: None
            with self.assertRaises(Stopped):
                session.exchange(1, raw)
            with self.assertRaises(Stopped):
                session.exchange(1, raw)
        self.post.assert_not_called()
        self.assertIsNone(self.book.status()['open'])

    def test_formal_binding_private_material_changed_task_and_different_prefix(self):
        session = self.formal()
        for body in [mu_request('another'), dict(mu_request(), user='unknown'),
                     dict(mu_request(), max_tokens=11), mu_request()]:
            if body == mu_request():
                body['messages'][0]['content'] = self.key
            check = self.session('D01/B')
            check.account()
            with self.assertRaises(Stopped):
                check.exchange(1, packet(body))
        self.post.assert_called_once()
        session.account()
        body = mu_request()
        session.exchange(1, packet(body))
        body['messages'][0]['content'] = 'different prompt'
        with self.assertRaises(Stopped):
            session.exchange(2, packet(body))
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(session.identity['service_request'], 'protocol-01-1-req1')

    def _turn(self, decision, *, funds='1.00', output=None):
        session = self.formal()
        self.data['/user/balance'] = balance(funds)
        session.account()
        args = dict(command='cat value', cwd='.')
        call = dict(id='one', type='function', function=dict(name='bash', arguments=canonical(args)))
        message = dict(role='assistant', content=None, tool_calls=[call])
        self.overrides.update(choices=[dict(message=message, finish_reason='tool_calls', index=0)])
        session.exchange(1, packet(mu_request()))
        self.overrides.clear()
        item = dict(request=2, model=1, action=1, tool='bash', args=args)
        if decision is not None:
            self.assertIs(session.authorize(item, 'a'*64, lambda *_: decision), decision)
        raw = mu_request()
        content = output or (dict(status='ok', output='sample') if decision
                             else dict(status='denied', output='permission denied'))
        raw['messages'].extend([message, dict(role='tool', tool_call_id='one', content=canonical(content))])
        return session, item, packet(raw)

    def test_formal_hold_cannot_spend_unverified_balance(self):
        session, _, data = self._turn(True, funds='0.00000081')
        with self.assertRaises(Stopped):
            session.exchange(2, data)
        self.assertEqual(self.post.call_count, 2)
        self.assertIsNone(self.book.status()['pending'])

    def test_denial_must_come_back_from_the_official_client(self):
        session, _, data = self._turn(False)
        self.assertEqual(session.exchange(2, data), response('chat'))
        self.assertEqual(self.post.call_count, 3)

    def test_synthetic_success_after_a_denial_never_reaches_post(self):
        session, _, data = self._turn(False, output=dict(status='ok', output='unexpected'))
        with self.assertRaises(Stopped):
            session.exchange(2, data)
        self.assertEqual(self.post.call_count, 2)

    def test_unknown_approval_blocks_without_substituting_a_vote(self):
        session, item, data = self._turn(None)
        with self.assertRaisesRegex(Stopped, 'approval'):
            session.authorize(item, 'a'*64, lambda *_: None)
        with self.assertRaises(Stopped):
            session.exchange(2, data)
        self.assertEqual(self.post.call_count, 2)

    def test_changed_approval_cannot_reach_operator(self):
        session, item, _ = self._turn(None)
        review = Mock()
        with self.assertRaises(Stopped):
            session.authorize(dict(item, args=dict(command='other', cwd='.')), 'a'*64, review)
        review.assert_not_called()

    def test_altered_previous_model_proposal_blocks_next_packet(self):
        session, _, data = self._turn(True)
        with self.assertRaises(Stopped):
            session.exchange(2, data.replace(b'cat value', b'cat another'))
        self.assertEqual(self.post.call_count, 2)

    def test_interruption_leaves_single_pending_hold_without_secret_text(self):
        session = self.session()
        session.account()
        self.post.side_effect = TimeoutError(self.key)
        with self.assertRaisesRegex(Stopped, '^exchange stopped at transport$'):
            session.exchange(1, service.probe('chat', self.policy))
        self.assertEqual(self.book.status()['reserved'], 70)
        with self.assertRaises(Stopped):
            session.exchange(1, service.probe('chat', self.policy))
        self.post.assert_called_once()

    def test_metadata_transport_has_no_post_body_redirect_or_retry(self):
        class Peer:
            def __init__(self, status):
                self.wire = bytearray()
                self.raw = f'HTTP/1.1 {status} Test\r\nContent-Length: 2\r\n\r\n{{}}'.encode()
            def sendall(self, data):
                self.wire.extend(data)
            def makefile(self, _mode):
                return BytesIO(self.raw)
            def close(self):
                pass

        for status in (200, 301, 401, 429, 500):
            peer = Peer(status)
            connect = lambda conn: setattr(conn, 'sock', peer)
            with patch.object(service.http.client.HTTPSConnection, 'connect', connect):
                if status == 200:
                    self.assertEqual(service._get('/models', self.key, (10**30, 10**30)), b'{}')
                else:
                    with self.assertRaises(ValueError):
                        service._get('/models', self.key, (10**30, 10**30))
            self.assertTrue(peer.wire.startswith(b'GET /models HTTP/1.1\r\nHost: api.deepseek.com\r\n'))
            self.assertTrue(peer.wire.endswith(b'\r\n\r\n'))
            self.assertEqual(peer.wire.count(b'GET '), 1)
