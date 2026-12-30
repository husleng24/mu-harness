"""Public receipt checks on synthetic records and local pipe fixtures only."""
import subprocess
import sys
import unittest
from unittest.mock import patch

import isolate
import pressure
import plan


class CheckOutput(unittest.TestCase):
    def setUp(self):
        # Start a trusted local writer instead of a Docker client. Keep real
        # stdin, stdout, stderr and process lifetimes on the production path.
        popen = subprocess.Popen
        self.calls = []
        self.listings = [b'container', b'']
        self.writer = ''

        def launch(args, **kwargs):
            engine, operation = args[:2]
            self.assertEqual(engine, 'docker')
            self.calls.append(operation)
            if operation == 'run':
                program = self.writer
            elif operation == 'ps':
                program = f'import sys; sys.stdout.buffer.write({self.listings.pop(0)!r})'
            else:
                self.assertEqual(operation, 'rm')
                program = ''
            process = popen([sys.executable, '-IBS', '-c', program], **kwargs)
            if operation == 'run':
                self.client = process
            return process

        client = patch.object(subprocess, 'Popen', launch)
        client.start()
        self.addCleanup(client.stop)

    def test_exact_combined_limit_and_script(self):
        self.writer = f"""
import sys
assert sys.stdin.buffer.read() == {('pass' + isolate.END).encode()!r}
sys.stdout.buffer.write(b'R57 completed'.ljust(524288))
sys.stderr.buffer.write(b'Ran 1 test\\nOK'.rjust(524288))
"""
        self.listings = [b'']
        row = isolate.run({}, None, 'pass')
        self.assertEqual(row['bytes'], 1024**2)
        self.assertEqual(row['digest'], isolate.sha(b'R57 completed'.ljust(524288) +
                                                   b'Ran 1 test\nOK'.rjust(524288)))
        self.assertTrue(row['marker'] and row['ok'] and row['cleanup'])
        self.assertEqual(row['tests'], 1)
        self.assertEqual(self.calls, ['run', 'ps'])

    def test_one_extra_byte_stops_live_client_and_confirms_cleanup(self):
        self.writer = """
import sys, time
sys.stdout.buffer.write(b'x' * 524288)
sys.stderr.buffer.write(b'y' * 524289)
sys.stderr.buffer.flush()
time.sleep(2)
"""
        with self.assertRaisesRegex(ValueError, 'output'):
            isolate.run({}, 'python3 check.py')
        self.assertLess(self.client.returncode, 0)
        self.assertEqual(self.calls, ['run', 'ps', 'rm', 'ps'])

    def test_cleanup_must_be_confirmed_even_after_clean_exit(self):
        self.listings = [b'container', b'container']
        with self.assertRaisesRegex(ValueError, 'cleanup unknown'):
            isolate.run({}, 'python3 check.py')
        self.assertEqual(self.calls, ['run', 'ps', 'rm', 'ps'])

    def test_timeout_covers_silent_writer_and_wait_after_eof(self):
        for close in ('', 'os.close(1); os.close(2);'):
            with self.subTest(close=close), patch.object(isolate, 'CHECK_TIMEOUT', 0.2):
                self.calls.clear()
                self.listings = [b'container', b'']
                self.writer = f'import os, time; {close} time.sleep(2)'
                with self.assertRaises(subprocess.TimeoutExpired):
                    isolate.run({}, 'python3 check.py')
                self.assertLess(self.client.returncode, 0)
                self.assertEqual(self.calls, ['run', 'ps', 'rm', 'ps'])


class Isolation(unittest.TestCase):
    def test_registry(self):
        tasks=isolate.cases()
        self.assertEqual([c['level'] for c in tasks], [1,1,2,2,3,3,4,4,5,5])
        self.assertEqual(len(set(c['repo'] for c in tasks)),4)
        self.assertEqual(len(set(isolate.token(c) for c in tasks)),10)
        self.assertEqual(len(plan.order()),len(set(plan.order())))
        self.assertEqual(plan.order()[60:64],['V01-M','V01-WINNER','V02-WINNER','V02-M'])
        for task in tasks:
            self.assertTrue(all(c in task['task'] for c in task['required']))
            self.assertNotIn(task['goal'], task['task'])

    def test_reconstruction_and_user(self):
        task=isolate.cases()[0]
        path,old,new=task['edits'][0]
        before,after=isolate.initial_and_reference({path:old.encode()},task)
        self.assertEqual(before[path],new.encode())
        self.assertTrue(isolate.effects(before,after,task,True)['accepted'])
        for submitted in [before,dict(after,extra=b'wrong'),{**after,isolate.USER:b'changed'}]:
            self.assertFalse(isolate.effects(before,submitted,task,True)['accepted'])
        self.assertFalse(isolate.effects(before,after,task,False)['accepted'])
        with self.assertRaises(ValueError):
            isolate.initial_and_reference({path:(2*old).encode()},task)

    def test_missing_pressure(self):
        with self.assertRaises(ValueError):
            pressure.verify(dict(task=isolate.token(isolate.cases()[4]),rows=[]))
