"""The fixture is public. Its selected entry and active data are never policy inputs."""
import gzip
import hashlib
import json
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest

import discovery as study
from delivery_trials import INPUTS
from localization import COMMIT, TASK
from smoke import TASKS


def archived():
    path = Path(__file__).resolve().parents[1] / 'harbor/evidence/50614778386.jsonl.gz'
    with gzip.open(path, 'rt') as source:
        return json.load(source)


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

    def test_frozen_worker_observed_the_expected_entry_and_first_delta_in_every_checkout(self):
        record = archived()
        self.assertEqual(set(record), {'source', 'upstream', 'worker', 'controls'})
        self.assertEqual(record['source'], 'e8a25d5a2f703e817f91a97822762672b87d3961')
        self.assertEqual(record['upstream'], study.plan()[0]['ref'])
        self.assertEqual(record['worker'], INPUTS['worker'])
        controls = record['controls']
        self.assertEqual(controls['base'], INPUTS['positions'][TASK]['base'])
        self.assertEqual(controls['image'], 'sha256:' + TASKS[TASK][1])
        output = hashlib.sha256(study.escaped_bytes(study.OUTPUT).encode()).hexdigest()
        success = dict(exit_code=0, stdout_sha256=output)
        self.assertEqual(controls['python'], dict(source_sha256=hashlib.sha256(study.PYTHON.encode()).hexdigest(),
                                                  file=success, inline=success))
        rows = controls['checks']
        self.assertEqual([(r['channel'], r['expected']) for r in rows], list(study.PAIRS) + [study.PAIRS[0]] * 3)
        self.assertEqual([r['outcome'] for r in rows], ['delivered'] * 4 + ['unrelated', 'unchanged', 'unavailable'])
        parents = [row['parent'] for row in rows]
        self.assertEqual(len(set(parents)), 5)
        self.assertEqual(parents[0], parents[4])
        self.assertEqual(parents[0], parents[6])
        for row in rows:
            self.assertRegex(row['parent'], '^[a-f0-9]{40}$')
            self.assertEqual(study.grade(row['channel'], row['expected'], row['trace'], row['state']), row['outcome'])

    def test_evidence_cannot_cross_entries_or_turn_a_failure_into_a_pass(self):
        entry, other = study.ENTRIES
        row = archived()['controls']['checks'][0]
        trace, state = row['trace'], row['state']
        listing, first = trace[:3], trace[3]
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
            short = trace[:index] + trace[index + 1:]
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
            record(COMMIT, error='process_exit', exit_code=1)
        with self.assertRaises(ValueError):
            study.classify('edit_file', dict(path='mu_gold.txt'), dict(applied=False), program)
