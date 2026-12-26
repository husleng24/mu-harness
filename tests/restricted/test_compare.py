"""Check the PTY comparison on fabricated local receipts only."""
import unittest
from compare import read_case


class TestCase(unittest.TestCase):
    def setUp(self):
        self.good = ('input 4 ' + 'a'*64 + '\nprompt refuse start\nprompt refuse action\n'
                     'prompt refuse verification\nprompt refuse export\nentry run refuse 0\n'
                     'dispatch {"request":1}\ndispatch {"request":2}\ndispatch {"request":3}\n'
                     'answer {"dispatches":3}\n'
                     'result {"ok":true,"outcome":"refused","posts":3,"started":1,"code":0}\n'
                     'cleanup {"empty":true,"removed":true,"unmounted":true,"exit":0,'
                     '"ok":true,"errors":[],"reason":"exited"}\nPASS run refuse\n')

    def test_refusal(self):
        self.assertEqual(read_case(self.good, "run", "refuse", {})["outcome"], "refused")

    def test_request_stop_still_needs_cleanup(self):
        raw = ('input 1 ' + 'a'*64 + '\nprompt budget start\nentry run budget 1\ndispatch {"request":1}\n'
               'result {"posts":1,"ok":false,"started":0,"code":-1,"stop":"request_budget",'
               '"diagnostic":"MU_SESSION_BUDGET"}\n'
               'cleanup {"ok":true,"removed":true,"empty":true,"unmounted":true,"exit":1,"reason":"exited"}\n'
               'stopped {"reason":"request_budget"}\nPASS run budget\n')
        self.assertEqual(read_case(raw, "run", "budget", {})["outcome"], "request_budget")
        with self.assertRaises(ValueError):
            read_case(raw.replace('"empty":true', '"empty":false'), "run", "budget", {})

    def test_incomplete_or_misleading(self):
        for old, new in [('refuse export', 'refuse action'), ('refused', 'staged'),
                         ('"request":2', '"request":1'), ('"empty":true', '"empty":false'),
                         ('PASS', 'published {}\nPASS'), ('"code":0', '"code":-1'),
                         ('PASS run refuse', '')]:
            with self.subTest(field=old), self.assertRaises(ValueError):
                read_case(self.good.replace(old, new), "run", "refuse", {})


if __name__ == "__main__":
    unittest.main()
