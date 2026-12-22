"""Audit independent grading, ledger continuity and the paired decision rule offline."""
import unittest

import deep_report
import runner


def sample(slot, solved=False):
    task, history = deep_report.SLOTS[slot]
    checksum, new, old = runner.DEEP_SWE[task]
    step = dict(utc=1797844123, status=200, model='deepseek-flash', input=10, hit=1, miss=9, output=5, max_tokens=16384,
                finish='tool_calls', tools=['run_process'], call_groups=[1], repeated=0, observations=0,
                reasoning_replays=0, elapsed_ms=2, request_bytes=30, tracked_before='clean')
    events = [step, dict(step, finish='stop', tools=[], call_groups=[], observations=1,
                         reasoning_replays=1, tracked_before='committed' if solved else 'clean')]
    row = dict.fromkeys((*runner.TOOL_COUNTS, *runner.DIAGNOSTICS), 0)
    row.update(slot=slot, task=task, checksum=checksum, history=history, client='mu-long', sample=1,
               valid=True, events=events, stop='complete', finish=0, session_error=0, host_error=0,
               error=None, chat_error='none', seconds=1, agent_ms=10, dispatches=2, dispatch_limit=256,
               steps=3, last_request_id=3, proposed=1, validated=1, authorized=1, executed=1,
               observations=1, outcomes=['ok'], denied=0, tool_errors=0, f2p_passed=new if solved else 0,
               f2p_total=new, p2p_passed=old, p2p_total=old, reward=int(solved),
               peak_cny=runner.peak_cny(events), prior_units=slot*runner.peak_units(events), prior_calls=2*slot,
               tracked_final=events[-1]['tracked_before'], delivery='both' if solved else 'pending')
    return row


class Comparison(unittest.TestCase):
    def test_checkpoint_neighbors_are_scoped_to_each_trial(self):
        def turn(native, *groups):
            return dict(observations=native, call_groups=list(groups))
        # The center reuses one distant proposal, one recent proposal, and
        # repeats a new proposal within the current batch. The final center
        # in the next trial has no right neighbor or earlier occurrence.
        first = [turn(0, 1), turn(1, 2), turn(2, 3), turn(3, 3), turn(0, 1, 3, 4, 4), turn(4, 4)]
        second = [turn(0, 1), turn(1, 2), turn(0, 3)]
        measurements = deep_report.checkpoint_neighbors([first, second])
        self.assertEqual(measurements['before'], dict(requests=2, proposals=2, repeated=1,
                                                     from_first_two=0, outside_tail=0))
        self.assertEqual(measurements['rebuild'], dict(requests=2, proposals=5, repeated=3,
                                                      from_first_two=1, outside_tail=1))
        self.assertEqual(measurements['after'], dict(requests=1, proposals=1, repeated=1,
                                                    from_first_two=0, outside_tail=0))
        self.assertEqual(deep_report.checkpoint_neighbors([[turn(0, 1)]])['rebuild']['requests'], 0)

    def test_gain_needs_transfer_and_no_losses(self):
        def compare(*wins):
            return deep_report.compare([sample(i, i in wins) for i in range(6)])

        self.assertFalse(compare(3)['retest'])
        self.assertFalse(compare(0, 4, 5)['retest'])
        self.assertIsNone(compare()['arms']['decision']['peak_cny_per_delivery'])
        good = compare(0, 3, 4)
        self.assertTrue(good['retest'])
        self.assertEqual(good['paired'], dict(wins=1, ties=2, losses=0))
        self.assertEqual(good['trials'][4]['first_commit'], 1)
        self.assertIsNone(good['trials'][1]['first_change'])
        arm = good['arms']['checkpoint']
        self.assertEqual((arm['executed'], arm['outcomes'], arm['native_requests']), (3, 3, 3))
        self.assertEqual(arm['estimated_cny_per_delivery'], round(arm['estimated_cny'] / 2, 8))

    def test_reward_without_delivery_is_preserved(self):
        for change in (dict(tracked_final='clean', delivery='pending'), dict(f2p_passed=0),
                       dict(p2p_passed=0), dict(stop='refusal', finish=1)):
            rows = [sample(i, i == 4) for i in range(6)]
            rows[4].update(change)
            with self.subTest(change=change):
                result = deep_report.compare(rows)
                self.assertFalse(result['retest'])
                self.assertEqual(result['trials'][4]['reward'], 1)
                self.assertFalse(result['trials'][4]['delivered'])

    def test_invalid_slot_is_charged_and_excluded_even_with_full_grade(self):
        rows = [sample(i, i in (0, 4)) for i in range(6)]
        row = rows[0]
        row.update(valid=False, stop='host', session_error=1, host_error=7, finish=-1,
                   observations=2, proposed=2, validated=2, authorized=2, executed=2, outcomes=['ok']*2,
                   steps=5, last_request_id=5)
        row['events'][-1].update(finish='tool_calls', tools=['run_process'], call_groups=[1], repeated=1)
        result = deep_report.compare(rows)
        self.assertEqual(result['paired'], dict(wins=1, ties=1, losses=0))
        self.assertEqual(result['calls'], 12)
        self.assertEqual(result['peak_cny'], runner.peak_cny(row['events']*6))
        self.assertFalse(result['retest'])
        self.assertEqual(result['arms']['decision']['deliveries'], 0)
        for change in (dict(valid=True), dict(tool_cleanup=1), dict(steps=4)):
            with self.assertRaises(ValueError):
                deep_report.compare([dict(row, **change), *rows[1:]])

    def test_inconsistent_receipts_and_budgets_fail_closed(self):
        rows = [sample(i) for i in range(6)]
        for change in (dict(slot=0), dict(prior_calls=0), dict(prior_units=0), dict(history='checkpoint'),
                       dict(peak_cny=0), dict(delivery='both'), dict(checksum='x'), dict(executed=0),
                       dict(events=[dict(event, status=503) for event in rows[1]['events']])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                deep_report.compare([rows[0], dict(rows[1], **change), *rows[2:]])
        for subset in (rows[:-1], rows + [rows[0]]):
            with self.assertRaises(ValueError):
                deep_report.compare(subset)

    def test_trace_must_support_each_observation(self):
        rows = [sample(i) for i in range(6)]
        first, last = rows[0]['events']
        for change in (dict(slot=False), dict(prior_units=False), dict(reward=True),
                       dict(f2p_passed=0.5), dict(sample=True), dict(rejected_index_bytes=65537),
                       dict(events=[dict(first, reasoning_replays=1), last]),
                       dict(events=[first, dict(last, request_bytes=runner.LIMIT+1)])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                deep_report.compare([dict(rows[0], **change), *rows[1:]])

    def test_price_stop_has_no_terminal_stream_or_action_inventory(self):
        trial = sample(0)
        events = trial['events'][:1]
        remaining = runner.peak_units(events)
        prior = runner.STUDY_UNITS - remaining
        trial.update(stop='cost_budget', events=events, peak_cny=runner.peak_cny(events), prior_units=prior)
        for key in (*runner.WORKER_COUNTS, 'outcomes', 'chat_error'):
            trial.pop(key, None)
        self.assertFalse(deep_report.score(trial, 0, 0, prior)['delivered'])
        for changed in (dict(outcomes=['ok']), dict(process_streams=[[0, 'clear', 'prefix']]), dict(executed=1)):
            with self.subTest(change=changed), self.assertRaises(ValueError):
                deep_report.score(dict(trial, **changed), 0, 0, prior)
