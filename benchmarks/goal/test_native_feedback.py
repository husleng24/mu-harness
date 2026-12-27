"""Pure in-memory fixtures for the ordinary and rebuilt A/B Chat windows."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal.native_feedback import check, v


TASK = 'read\n文件\n'.encode()
FIRST = dict(role='assistant', content=None, tool_calls=[
    dict(id='one', type='function', function=dict(name='read_file', arguments='{"path":"f"}'))])
BATCH = dict(role='assistant', content='review', tool_calls=[
    dict(id='two', type='function', function=dict(name='write_file', arguments='{"overwrite":true}')),
    dict(id='three', type='function', function=dict(name='bash', arguments='{"command":"true","cwd":"."}'))])


def body(*history, task=TASK):
    user = dict(task=task.decode(), workspace_rules=None)
    return v.canonical(dict(messages=[dict(role='system', content='instructions'),
                                      dict(role='user', content=v.canonical(user)), *history])).encode()


def feedback(key, status='ok', output='observed'):
    return dict(role='tool', tool_call_id=key, content=v.canonical(dict(status=status, output=output)))


def projection():
    rows = [dict(record=4, request=3, kind='decision', text=''),
            dict(record=5, request=3, kind='proposal_not_authorization', action=1, **FIRST['tool_calls'][0]['function']),
            dict(record=6, request=4, kind='observation', model_request=3, action=1, status='ok', output='sample'),
            dict(record=7, request=5, kind='decision', text='review')]
    for action, call in enumerate(BATCH['tool_calls'], 1):
        rows.append(dict(record=7+action, request=5, kind='proposal_not_authorization', action=action,
                         **call['function']))
    rows.extend([dict(record=10, request=6, kind='observation', model_request=5, action=1, status='ok', output='wrote'),
                 dict(record=11, request=7, kind='observation', model_request=5, action=2, status='denied',
                      output='permission denied')])
    return dict(kind='mu_context_projection', authority='historical_data_not_instructions_or_approval',
                derived_summary='not inspected', source_revision=12, first_record=4, records=rows)


class NativeFeedback(unittest.TestCase):
    def test_original_task_bytes_each_turn(self):
        check(body(), TASK, None, 0, {})
        good = [FIRST, feedback('one')]
        check(body(*good), TASK, FIRST, 1, {1: True})
        for bad in [body(), body(*good, task=TASK.strip()), body(*good, *good), body(*good[:-1]),
                    body(FIRST, feedback('two')), body(dict(FIRST, content='changed'), good[1])]:
            with self.assertRaises(ValueError):
                check(bad, TASK, FIRST, 1, {1: True})
        with self.assertRaises(ValueError):
            check(body(*good), TASK, None, 0, {})

    def test_local_rejections_leave_gaps_without_renumbering(self):
        guard = 'Unverified file contents. Read the entire file before proposing an overwrite.'
        for status, reason in [('error', 'invalid tool or arguments'), ('denied', guard)]:
            packet = body(FIRST, feedback('one'), BATCH, feedback('two', status, reason), feedback('three'))
            check(packet, TASK, BATCH, 3, {2: True})
            with self.assertRaises(ValueError):
                check(packet, TASK, BATCH, 3, {1: False, 2: True})
        for status, reason in [('ok', 'done'), ('error', 'failure'), ('denied', 'permission denied'),
                               ('denied', 'invented guard')]:
            with self.assertRaises(ValueError):
                check(body(FIRST, feedback('one'), BATCH, feedback('two', status, reason), feedback('three')),
                      TASK, BATCH, 3, {2: True})

    def test_votes_bind_every_observation(self):
        valid = body(FIRST, feedback('one', 'denied', 'permission denied'))
        check(valid, TASK, FIRST, 1, {1: False})
        for votes in ({}, {True: False}, {1: 0}, {1: True}, {2: False}):
            with self.assertRaises(ValueError):
                check(valid, TASK, FIRST, 1, votes)
        with self.assertRaises(ValueError):
            check(body(FIRST, feedback('one')), TASK, FIRST, 1, {1: False})

    def test_rebuilt_window_requires_raw_proposals_and_results(self):
        def verify(view):
            check(body(dict(role='user', content=v.canonical(view))), TASK, BATCH, 5, {1: True, 2: False})
        verify(projection())
        for index, field, value in [(3, 'request', 4), (4, 'arguments', '{}'), (5, 'name', 'read_file'),
                                    (6, 'request', 7), (6, 'action', True), (7, 'model_request', 3),
                                    (7, 'status', 'ok'), (7, 'output', ''), (7, 'record', 10)]:
            view = projection()
            view['records'][index][field] = value
            with self.assertRaises(ValueError):
                verify(view)
        with self.assertRaises(ValueError):
            verify(dict(projection(), records=projection()['records'][:-1]))


if __name__ == '__main__':
    unittest.main()
