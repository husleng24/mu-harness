"""Offline native frame checks across the trusted worker and meter boundary."""
from io import BytesIO
import hashlib
import unittest
from unittest.mock import Mock
import guest
import native_frames as link

OPEN = b'1 open 70 393216 4\nabc\n'
MODEL = b'2 model 2\n{}'
APPROVE = b'3 approve 2 1 1 4 2\nbash{}'
WIRE = b'2 model 2\n{}'


class Envelopes(unittest.TestCase):
    def test_one_grant_one_action_and_authenticated_close(self):
        for mode in (b'git', b'execute', b'deny'):
            messages = [b'native-1 '+OPEN, b'native-2 '+MODEL, b'native-3 '+APPROVE, b'closed']
            request = Mock(side_effect=messages)
            capture = Mock()
            d = link.Desktop(request, Mock(side_effect=[b'open', mode]), capture=capture)
            self.assertEqual(d.turn(b''), OPEN)
            self.assertTrue(d.authorize(1))
            self.assertEqual(d.turn(b'1 yes\n'), MODEL)
            self.assertEqual(d.turn(WIRE), APPROVE)
            self.assertEqual(d.authorize(3), mode != b'deny')
            reply = b'3 no\n' if mode == b'deny' else b'3 yes\n'
            self.assertIsNone(d.turn(reply))
            self.assertEqual([k.args[0] for k in request.call_args_list], [
                b'start', b'native-1 open 1 yes\n', b'native-2 model '+WIRE, b'native-3 '+mode+b' '+reply])
            self.assertTrue(d.ended)
            self.assertEqual(capture.request.call_count, 3)
            self.assertEqual(capture.response.call_count, 3)
            with self.assertRaises(ValueError):
                d.turn(b'')

    def test_guest_refuses_substitution(self):
        for kind, msg in [(b'approve', b'git 3 yes\n'), (b'execute', b'git 3 no\n'),
                          (b'open', b'git 3 yes\n'), (b'execute', b'execute 3 yes\nx'),
                          (b'execute', b'deny 3 yes\n'), (b'model', b'model 3 model 2\n{}{}')]:
            with self.assertRaises(ValueError):
                link.answer(3, kind, msg)
        for bad in (b'3 model 2\n{}', MODEL+b'x', b'2 approve 1 1 4 4 2\nbash{', b'2 open 3 4 2\n{}'):
            with self.assertRaises(ValueError):
                link.question(2, bad)

    def test_cannot_escalate_git_or_reopen_after_link_loss(self):
        for message in (b'closed', b'native-2 '+OPEN, b'', b'junk'):
            d = link.Desktop(Mock(return_value=message), Mock())
            with self.assertRaises(ValueError):
                d.turn(b'')
            with self.assertRaises(ValueError):
                d.turn(b'')
        d = link.Desktop(Mock(return_value=b'native-1 '+OPEN), Mock(return_value=b'git'))
        d.turn(b'')
        with self.assertRaises(ValueError):
            d.authorize(1)

    def test_console_envelopes_cover_raw_newlines_and_a_full_reply(self):
        wire = b'model 2 model 1048576\n'+b'x'*1048576
        replies = BytesIO()
        for seq, raw in enumerate((b'open 1 yes\n', wire, b'git 3 yes\n'), 1):
            guest.write_reply(replies, link.key(seq), raw, hashlib.sha256(raw).hexdigest())
        out = BytesIO()
        c = link.Console(BytesIO(replies.getvalue()), out)
        self.assertEqual(c.turn(OPEN), b'1 yes\n')
        self.assertEqual(c.turn(MODEL), wire[6:])
        self.assertEqual(c.turn(APPROVE), b'3 yes\n')
        self.assertEqual(c.mode, b'git')
        self.assertEqual(len(out.getvalue().splitlines()), 3)


if __name__ == '__main__':
    unittest.main()
