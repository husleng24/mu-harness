"""Correlate trace fragments using public model/action/observation identifiers."""
import unittest

from pressure import parse_log, verify_feedback


class PublicIds(unittest.TestCase):
    def test_serial_batch(self):
        log = ('decision request=1 kind=0 bytes=0\n'
               'proposed model_request=1 action=1\n'
               'proposed model_request=1 action=2\n'
               'observation request=2 model_request=1 action=1 status=0 bytes=7\n'
               'observation request=3 model_request=1 action=2 status=2 bytes=0\n'
               'decision request=4 kind=1 bytes=2\n')
        turns = parse_log(log)
        self.assertEqual(turns[0]['calls'][1]['status'], 'denied')
        self.assertEqual(turns[0]['calls'][1]['observation'], 3)
        for wrong in [log.replace('request=3 model_request=1','request=3 model_request=2'),
                      log.replace('request=3 model_request=1 action=2','request=3 model_request=1 action=1'),
                      log.replace('proposed model_request=1 action=1\n',''),
                      log.replace('action=2 status=2','action=2 status=9')]:
            with self.assertRaises(ValueError):
                parse_log(wrong)

    def test_model_visible_feedback_must_match_calls(self):
        calls = [dict(tool_id='t1c0', status='ok')]
        body = dict(messages=[dict(role='tool', tool_call_id='t1c0',
                                   content='{"status":"ok","output":"test"}')])
        verify_feedback(body, calls)
        body['messages'][0]['tool_call_id'] = 'other'
        with self.assertRaises(ValueError):
            verify_feedback(body, calls)


if __name__ == '__main__':
    unittest.main()
