"""Pure in-memory fixtures for the ordinary and rebuilt A/B Chat windows."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal.native_feedback import check, recent, v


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

    def test_only_registered_candidate_configuration_enables_extension(self):
        def driver(tag):
            return dict(commit=tag*40, config_sha256=tag*64, driver_build_sha256=tag*64,
                        arch='x86_64', entry='mu_submission_open/run', binary_sha256=tag*64)
        plan = dict(versions=dict(B=driver('b'), C=driver('c'), F=dict(driver('b'), release={'arch': 'aarch64'})))
        for position in ('R34/D1/A', 'R39/D1/B', 'R40/V1/B', 'R41/T2/F'):
            self.assertFalse(recent(plan, position))
        for position in ('R40/D1/C', 'R40/V1/C'):
            self.assertTrue(recent(plan, position))
        plan['versions']['F']['config_sha256'] = 'c'*64
        with self.assertRaises(ValueError):
            recent(plan, 'R41/T2/F')
        plan['versions']['F'].update(driver('c'))
        self.assertTrue(recent(plan, 'R41/T2/F'))

    def test_third_group_is_version_and_byte_bounded(self):
        def raw(first, middle):
            return body(FIRST, feedback('one', output=first), FIRST, feedback('one', output=middle),
                        FIRST, feedback('one', output='x'))

        def verify(packet, extended=True):
            check(packet, TASK, FIRST, 5, {1: True}, extended=extended)

        good = raw('界'*2731, 'y'*57342)
        verify(good)
        for data, flag in [(good, False), (good, 1), (raw('x'*8192, 'y'), True),
                           (raw('界'*2731, 'y'*57343), True)]:
            with self.assertRaises(ValueError):
                verify(data, flag)

    def test_rebuilt_three_groups_link_all_actions_to_their_decisions(self):
        def verify(view, *, extended=True, vote=False):
            data = body(dict(role='user', content=v.canonical(view)))
            check(data, TASK, BATCH, 7, {1: True, 2: vote}, extended=extended)

        view = projection()
        rows = view['records']
        rows[2]['output'] = 'x'*8193
        for row in rows[3:]:
            row['record'] += 3
            row['request'] += 2
            if 'model_request' in row:
                row['model_request'] += 2
        rows[3:3] = [dict(rows[0], record=7, request=5), dict(rows[1], record=8, request=5),
                     dict(rows[2], record=9, request=6, model_request=5, output='y')]
        view['source_revision'] = 15
        verify(view)
        for kwargs in (dict(extended=False), dict(vote=True)):
            with self.assertRaises(ValueError):
                verify(view, **kwargs)
        for idx, key, value in [(0, 'request', 4), (1, 'action', 2), (2, 'output', 'x'*8192),
                                (3, 'request', 6), (4, 'request', True), (5, 'model_request', 3),
                                (5, 'output', 'y'*57344), (7, 'arguments', '{}'), (9, 'action', 2)]:
            with self.assertRaises(ValueError):
                verify(dict(view, records=rows[:idx]+[{**rows[idx], key: value}]+rows[idx+1:]))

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
