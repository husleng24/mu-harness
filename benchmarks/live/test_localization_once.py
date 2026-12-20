"""The one-shot ref must never reuse a paid position or receive an unfrozen task."""
import unittest
import localization as study
import localization_once as once


class OneShot(unittest.TestCase):
    def test_first_push_only_and_only_the_frozen_matrix(self):
        env = dict(GITHUB_ACTIONS='true', GITHUB_RUN_ATTEMPT='1', GITHUB_RUN_NUMBER='10',
                   APPROVED_RUN_NUMBER='10', GITHUB_EVENT_NAME='push', GITHUB_REF=study.REF,
                   GITHUB_REPOSITORY='husleng24/mu-harness', GITHUB_ACTOR='husleng24')
        event = dict(ref=study.REF, created=True)
        for job in study.plan():
            self.assertTrue(once.permitted(env, event, job['task'], job['client']))
        for bad in (dict(GITHUB_RUN_ATTEMPT='2'), dict(GITHUB_RUN_NUMBER='11'),
                    dict(GITHUB_REF=study.delivery.REF), dict(GITHUB_EVENT_NAME='workflow_dispatch')):
            self.assertFalse(once.permitted(dict(env, **bad), event, study.TASK, 'blue-locate'))
        self.assertFalse(once.permitted(env, dict(event, created=False), study.TASK, 'blue-locate'))
        self.assertFalse(once.permitted(env, event, study.TASK, 'informed'))
        self.assertFalse(once.permitted(env, event, 'other', 'blue-locate'))
        self.assertEqual(4 * study.REQUESTS, 128)
        self.assertEqual(4 * study.PEAK, 4)
