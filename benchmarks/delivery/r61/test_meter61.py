"""Offline R61 tests. All cases replace the only HTTPS exchange."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from r61 import meter61 as m
import inference


KEY = 'offline-only'
SLOT = m.ORDER[0]
PACKET = inference._packet(dict(model='local', messages=[dict(role='user', content='private prompt')],
                                tools=[dict(type='function', function=dict(name='read_file'))]))


def reply(reason='stop', hit=3, miss=5, output=4, **changes):
    message = dict(role='assistant', content='private text')
    if reason == 'tool_calls':
        message['tool_calls'] = [dict(id='a', type='function', function=dict(name='read_file', arguments='{}'))]
    obj = dict(model=m.MODEL, choices=[dict(index=0, message=message, finish_reason=reason)],
               usage=dict(prompt_tokens=hit+miss, completion_tokens=output, total_tokens=hit+miss+output,
                          prompt_cache_hit_tokens=hit, prompt_cache_miss_tokens=miss))
    return 200, json.dumps(dict(obj, **changes)).encode()


class MeterTests(unittest.TestCase):
    def setUp(self):
        self.send = self.enterContext(patch.object(m.transport, '_exchange', return_value=reply()))
        self.events = []
        self.book = m.Meter(SLOT, self.events.append, KEY)

    def test_order_and_redaction(self):
        def send(path, key, body, deadline):
            self.assertEqual((path, key, body), ('/chat/completions', KEY, PACKET))
            self.assertEqual(self.events[-1]['deadline_ms'], deadline)
            self.assertEqual(self.events[-1]['reserved'], 216268800)
            self.assertEqual(m.verify(SLOT, self.events)['held'], m.HOLD)
            with self.assertRaises(m.Stopped):
                self.book.exchange(PACKET, 0)
            return reply('tool_calls' if len(self.events) == 1 else 'stop')
        self.send.side_effect = send
        for n in range(2):
            self.book.exchange(PACKET,n)
            self.assertEqual(self.events,self.book.events)
        with self.assertRaises(m.Stopped):
            self.book.exchange(PACKET,2)
        self.assertEqual(self.send.call_count,2)
        self.assertEqual(m.verify(SLOT,self.events),
                         dict(spent=8424,held=0,calls=2,hit=6,miss=10,output=8))
        for secret in (KEY,'private prompt','private text'):
            self.assertNotIn(secret,json.dumps(self.events))
        self.assertTrue(all(len(json.dumps(row)) < 2048 for row in self.events))

    def test_slot_and_total_at_exact_boundary(self):
        self.assertEqual(len(m.ORDER)*m.SLOT,1998000000)
        self.assertEqual(m.TOTAL,2000000000)
        self.send.side_effect = [reply('tool_calls',0,583652,1),
                                 reply('stop',0,1048576,8192)]
        self.book.exchange(PACKET,0)
        self.book.exchange(PACKET,1)
        self.assertEqual(m.verify(SLOT,self.events)['spent'],333000000)

    def test_limit_with_no_unconfirmed_request(self):
        self.send.return_value = reply('tool_calls',0,583653,1)
        self.book.exchange(PACKET,0)
        with self.assertRaises(m.Capacity):
            self.book.exchange(PACKET,1)
        self.assertEqual(self.send.call_count,1)
        self.assertEqual(m.verify(SLOT,self.events)['held'],0)

    def test_reject_unapproved_request(self):
        with self.assertRaises(ValueError):
            m.Meter('D01-M', self.events.append, KEY)
        for changes in [dict(model='other'),dict(reasoning_effort='max'),dict(stream=True),
                        dict(tools=[dict(type='web_search')]),dict(thinking=dict(type='disabled')),
                        dict(n=2),dict(max_tokens=8193),dict(unknown=True)]:
            body = json.dumps(dict(json.loads(PACKET), **changes)).encode()
            with self.assertRaises(m.Stopped):
                m.Meter(SLOT, self.events.append, KEY).exchange(body,0)
        for key,turn in [(None,0),('bad key',0),(KEY,1),(KEY,False)]:
            with self.assertRaises(m.Stopped):
                m.Meter(SLOT, self.events.append, key).exchange(PACKET,turn)
        self.assertFalse(self.events)
        self.send.assert_not_called()

    def test_lost_storage_ack(self):
        for phase in ('reserve','settle'):
            def write(row):
                if row['kind'] == phase:
                    raise OSError(KEY)
            self.send.reset_mock()
            book = m.Meter(SLOT,write,KEY)
            with self.assertRaises(m.Stopped) as error:
                book.exchange(PACKET,0)
            self.assertNotIn(KEY,str(error.exception))
            self.assertEqual(m.verify(SLOT,book.events)['held'],m.HOLD)
            with self.assertRaises(m.Stopped):
                book.exchange(PACKET,0)
            self.assertEqual(self.send.call_count,int(phase=='settle'))

    def test_unconfirmed_holds_maximum(self):
        for response in (TimeoutError(KEY),(429,b''), (200,b'not JSON'),reply(model='other'),
                         reply(usage={}),reply(output=8193),reply(hit=0,miss=1048577)):
            self.send.reset_mock()
            self.send.side_effect = [response]
            book = m.Meter(SLOT,self.events.append,KEY)
            for _ in range(2):
                with self.assertRaises(m.Stopped) as error:
                    book.exchange(PACKET,0)
                self.assertNotIn(KEY,str(error.exception))
            self.assertEqual(self.send.call_count,1)
            self.assertEqual(m.verify(SLOT,book.events)['held'],m.HOLD)

    def test_unusable_but_metered(self):
        for response, kind in [(reply('length'),m.Capacity),(reply(choices=[]),m.Stopped)]:
            self.send.return_value = response
            book = m.Meter(SLOT,self.events.append,KEY)
            with self.assertRaises(kind):
                book.exchange(PACKET,0)
            self.assertEqual(m.verify(SLOT,book.events)['spent'],4212)
            self.assertEqual(m.verify(SLOT,book.events)['held'],0)

    def test_expired_after_persist(self):
        with patch.object(m.time,'time_ns',side_effect=[10**9,151*10**9]):
            with self.assertRaises(m.Stopped):
                self.book.exchange(PACKET,0)
        self.send.assert_not_called()
        self.assertEqual(m.verify(SLOT,self.events)['held'],m.HOLD)

    def test_late_usage_is_settled_without_release(self):
        with patch.object(m.time,'time_ns',side_effect=[10**9,10**9,151*10**9]):
            with self.assertRaises(m.Stopped):
                self.book.exchange(PACKET,0)
        self.assertEqual(m.verify(SLOT,self.events)['spent'],4212)
        self.assertEqual(self.events[-1]['finish'],'unusable')
        with self.assertRaises(m.Stopped):
            self.book.exchange(PACKET,1)
        self.assertEqual(self.send.call_count,1)

    def test_settlement_ack_must_precede_both_deadlines(self):
        self.send.return_value = reply('tool_calls')
        limit = m.CALL_MS * 1_000_000
        for clock in ('time_ns', 'monotonic_ns'):
            for delay in (limit - 1, limit):
                with self.subTest(clock=clock, delay=delay), \
                        patch.object(m.time, 'time_ns', return_value=10**9), \
                        patch.object(m.time, 'monotonic_ns', return_value=10**9):
                    self.send.reset_mock()
                    rows = []

                    def persist(row):
                        rows.append(row)
                        if row['kind'] == 'settle':
                            getattr(m.time, clock).return_value += delay

                    book = m.Meter(SLOT, persist, KEY)
                    if delay < limit:
                        self.assertEqual(book.exchange(PACKET, 0)['choices'][0]['finish_reason'], 'tool_calls')
                    else:
                        with self.assertRaisesRegex(m.Stopped, 'release'):
                            book.exchange(PACKET, 0)
                        with self.assertRaisesRegex(m.Stopped, 'closed'):
                            book.exchange(PACKET, 1)
                    self.assertEqual(book.events, rows)
                    self.assertEqual(rows[-1]['finish'], 'tool_calls')
                    totals = m.verify(SLOT, rows)
                    self.assertEqual((totals['spent'], totals['held'], self.send.call_count), (4212, 0, 1))

    def test_full_request_limit(self):
        self.send.return_value = reply('tool_calls')
        for turn in range(m.MAX_REQUESTS):
            self.book.exchange(PACKET,turn)
        with self.assertRaises(m.Capacity):
            self.book.exchange(PACKET,m.MAX_REQUESTS)
        self.assertEqual(self.send.call_count,70)
        self.assertEqual(m.verify(SLOT,self.events)['held'],0)

    def test_evidence_tampering(self):
        self.book.exchange(PACKET,0)
        for idx,change in [(0,dict(turn=True)), (0,dict(reserved=1)), (1,dict(slot=m.ORDER[1])),
                           (1,dict(charged=0)), (1,dict(request_sha256='0'*64)), (1,dict(input=9))]:
            data = self.book.events
            data[idx].update(change)
            with self.assertRaises(ValueError):
                m.verify(SLOT,data)
        with self.assertRaises(ValueError):
            m.verify(SLOT,self.events + self.events)
        self.assertEqual(m.verify(SLOT,self.events)['spent'],4212)


if __name__ == '__main__':
    unittest.main()
