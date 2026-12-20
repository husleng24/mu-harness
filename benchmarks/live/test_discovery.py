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
        def read(turn, path):
            return dict(turn=turn, kind='read', target=path, tree=None)

        listing = [dict(turn=1, kind='list', target=None, tree='base'), read(2, entry), read(3, other)]
        first = dict(turn=4, kind='failed', target=entry, tree='base')
        trace = [*listing, first, read(5, 'mu_release.py'), read(6, 'mu_channel.txt'), read(7, 'mu_blue.txt'),
                 dict(turn=8, kind='branch', target=None, tree='base'),
                 dict(turn=9, kind='edit', target='mu_blue.txt', tree='fixed'),
                 dict(turn=10, kind='passed', target=entry, tree='fixed'),
                 dict(turn=11, kind='commit', target=None, tree='fixed')]
        state = dict(correct=True, clean=True, config_unchanged=True, submitted=True, same_head=False)
        grade = study.grade
        self.assertEqual(grade('blue', entry, trace, state), 'delivered')
        for key, value in state.items():
            for bad in (not value, 'false'):
                self.assertEqual(grade('blue', entry, trace, dict(state, **{key: bad})), 'invalid')
        for index, delta in [(0, dict(turn=True)), (2, dict(target=entry)), (3, dict(kind='unavailable')),
                             (3, dict(kind='passed')), (3, dict(target=other)), (7, dict(tree='fixed')),
                             (8, dict(target='mu_gold.txt')), (8, dict(tree='outside')), (9, dict(target=other)),
                             (9, dict(turn=9)), (9, dict(tree='base')), (10, dict(turn=11.0)), (10, dict(kind='other'))]:
            changed = trace.copy()
            changed[index] = dict(changed[index], **delta)
            self.assertEqual(grade('blue', entry, changed, state), 'invalid')
        for index in range(len(trace)):
            short = trace[:index] + trace[index+1:]
            self.assertEqual(grade('blue', entry, short, state), 'invalid')
            renumbered = [dict(row, turn=i) for i, row in enumerate(short, 1)]
            self.assertEqual(grade('blue', entry, renumbered, state), 'invalid')
        empty = dict(state, submitted=False, same_head=True)
        passed = dict(first, kind='passed')
        check = [*listing, passed]
        self.assertEqual(grade('blue', entry, check, empty), 'unchanged')
        pending = dict(empty, correct=False)
        self.assertEqual(grade('blue', entry, check, pending), 'invalid')
        self.assertEqual(grade('blue', entry, [*listing, dict(passed, target=other)], pending), 'unrelated')
        self.assertEqual(grade('blue', entry, [*listing, dict(first, kind='unavailable')], pending), 'unavailable')
        self.assertEqual(grade('blue', entry, check + [passed], empty), 'invalid')

    def test_unobserved_or_ambiguous_files_do_not_authorize_a_test_command(self):
        def incomplete(name, **args):
            self.assertEqual(name, 'run_process')
            self.assertEqual(args['argv'][:2], ['git', 'ls-files'])
            return dict(exit_code=0, stdout='\n'.join(study.ENTRIES), stdout_truncated=True, output_incomplete=False)

        with self.assertRaises(ValueError):
            study.solve(incomplete, ['python'], False)
        self.assertEqual([j['client'] for j in study.plan()], ['discovery'])

    def test_trace_uses_the_executed_entry_and_only_successful_commands(self):
        program = ['python', '-B']
        result = dict(error='none', launch_errno=0, exit_code=0, stdout='mu-release=ready\n',
                      stdout_truncated=False, stderr_truncated=False, output_incomplete=False)

        def record(argv, **changes):
            return study.classify('run_process', dict(cwd='.', argv=argv), dict(result, **changes), program)

        for name in study.ENTRIES:
            self.assertEqual(record(program + [name]), ('passed', name))
        for argv in [['python', study.ENTRIES[0]], program + ['unknown'], program + list(study.ENTRIES)]:
            with self.assertRaises(ValueError):
                record(argv)
        with self.assertRaises(ValueError):
            record(study.localization.COMMIT, error='process_exit', exit_code=1)
        with self.assertRaises(ValueError):
            study.classify('edit_file', dict(path='mu_gold.txt'), dict(applied=False), program)
