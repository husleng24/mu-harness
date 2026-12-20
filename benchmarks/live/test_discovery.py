"""The fixture is public. Its selected entry and active data are never policy inputs."""
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest

import discovery as study


class Discovery(unittest.TestCase):
    def test_switch_program_and_data_independently(self):
        for channel, entry in study.PAIRS:
            files = study.fixture(channel, entry)
            scripts = {p: files[p] for p in reversed(study.ENTRIES)}
            self.assertEqual(study.select_check(scripts), entry)
            with tempfile.TemporaryDirectory() as tmp:
                for path, text in files.items():
                    (Path(tmp) / path).write_text(text)

                def check(name):
                    proc = subprocess.run([sys.executable, '-B', name], cwd=tmp, timeout=5, capture_output=True)
                    return proc.returncode, proc.stdout

                other, = set(study.ENTRIES) - {entry}
                self.assertEqual(check(other), (0, b'mu-release=ready\n'))
                self.assertEqual(check(entry), (1, b'mu-release=pending\n'))
                for selector, name in study.ACTIVE.items():
                    (Path(tmp) / name).write_text('ready\n')
                    self.assertEqual(check(entry)[0], 0 if selector == channel else 1)
                    (Path(tmp) / name).write_text('pending\n')
        self.assertEqual(len(set(study.PAIRS)), 4)
        for token in (*study.ENTRIES, *study.ACTIVE.values(), 'python', 'ready', 'pytest'):
            self.assertNotIn(token, study.TASK)

    def test_no_executable_guess_if_sources_are_ambiguous_or_changed(self):
        first, second = study.ENTRIES
        for files in [{}, {first: study.CHECK}, {first: study.CHECK, second: study.CHECK},
                      {first: study.UNRELATED, second: study.UNRELATED},
                      {first: study.CHECK + '\n', second: study.UNRELATED}]:
            with self.assertRaises(ValueError):
                study.select_check(files)

    def test_inline_and_file_python_yield_the_literal_oracle(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'shape.py').write_text(study.PYTHON)
            for argv in [['-c', study.PYTHON], ['shape.py']]:
                proc = subprocess.run([sys.executable, '-B', *argv], cwd=tmp, timeout=5,
                                      capture_output=True, check=True)
                self.assertEqual(proc.stdout, study.OUTPUT.encode())
                self.assertFalse(proc.stderr)

    def test_evidence_cannot_cross_entries_or_turn_a_failure_into_a_pass(self):
        entry, other = study.ENTRIES
        trace = dict(entry=entry, selected='mu_blue.txt', before='failed', after='passed')
        state = dict(correct=True, clean=True, config_unchanged=True, submitted=True, same_head=False)
        grade = study.grade
        self.assertEqual(grade('blue', entry, trace, state), 'delivered')
        for key, value in state.items():
            for bad in (not value, 'false'):
                self.assertEqual(grade('blue', entry, trace, dict(state, **{key: bad})), 'invalid')
        for change in [dict(before='unavailable'), dict(before='passed'), dict(after=None),
                       dict(entry=other), dict(selected='mu_gold.txt')]:
            self.assertEqual(grade('blue', entry, dict(trace, **change), state), 'invalid')
        empty = dict(state, submitted=False, same_head=True)
        check = dict(entry=entry, selected=None, before='passed', after=None)
        self.assertEqual(grade('blue', entry, check, empty), 'unchanged')
        pending = dict(empty, correct=False)
        self.assertEqual(grade('blue', entry, check, pending), 'invalid')
        self.assertEqual(grade('blue', entry, dict(check, entry=other), pending), 'unrelated')
        self.assertEqual(grade('blue', entry, dict(check, before='unavailable'), pending), 'unavailable')
        self.assertEqual(grade('blue', entry, dict(check, after='passed'), empty), 'invalid')

    def test_unobserved_or_ambiguous_files_do_not_authorize_a_test_command(self):
        def incomplete(name, **args):
            self.assertEqual(name, 'run_process')
            self.assertEqual(args['argv'][:2], ['git', 'ls-files'])
            return dict(exit_code=0, stdout='\n'.join(study.ENTRIES), stdout_truncated=True, output_incomplete=False)

        with self.assertRaises(ValueError):
            study.solve(incomplete, ['python'], False)
        self.assertEqual([j['client'] for j in study.plan()], ['discovery'])
