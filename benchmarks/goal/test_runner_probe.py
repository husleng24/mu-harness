"""Check the diagnostic boundary with generated text, no assignment or guest."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import grade_signals as signals
import runner_export
import runner_probe as probe


class Signals(unittest.TestCase):
    def test_error_counts_without_input(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder/'base_run.log').write_bytes(b'EACCES private.name\nEACCES\ngetaddrinfo')
            (folder/'new_run.log').symlink_to(folder/'base_run.log')
            report = signals.inspect(folder, io.BytesIO(b'private.name ENOENT'))
            self.assertEqual(report['base_run.log']['access'], 2)
            self.assertEqual(report['base_run.log']['dns'], 1)
            self.assertEqual(report['verifier']['missing'], 1)
            self.assertNotIn('new_run.log', report)
            raw = b'SIGNALS '+json.dumps(report).encode()+b'\n'
            self.assertNotIn(b'private', raw)
            self.assertEqual(probe.extract(raw), report)
            self.assertEqual(signals.counts(b'x'*(signals.CAP+1)), dict(oversized=True))

    def test_compiler_locations_reduce_to_categories_in_the_guest(self):
        patch = (b'diff --git a/pkg/local.go b/pkg/local.go\n+++ b/pkg/local.go\n'
                 b'@@ -1,0 +5,3 @@\n+func Added() {\n+  Local()\n+}\n')
        raw = (b'pkg/local.go:6:2: undefined: Local\n'
               b'pkg/other_test.go:8:7: undefined: Added\n'
               b'pkg/other.go:9:13: cannot use item as value\n'
               b'pkg/local.go:2:2: missing return\n')
        out = signals.counts(raw, signals.additions(patch))
        for tag in ('go_added_line', 'go_existing_line', 'go_test_line', 'go_other_line', 'go_added_symbol'):
            self.assertEqual(out[tag], 1)
        self.assertEqual(out['go_undefined'], 2)
        self.assertNotIn('Local', str(out))
        self.assertNotIn('.go', str(out))
        self.assertEqual(probe.extract(b'SIGNALS '+json.dumps({'verifier':out}).encode())['verifier'], out)

    def test_reject_raw_text_duplicates_or_forged_counts(self):
        marker = b'SIGNALS {"verifier":{"bytes":0}}\n'
        for raw in (marker+marker, b'', marker.replace(b'0', b'true'), marker.replace(b'0', b'-1'),
                    marker.replace(b'bytes', b'source'), marker.replace(b'0', b'"sensitive"'),
                    marker.replace(b'verifier', b'untrusted')):
            with self.assertRaises(ValueError):
                probe.extract(raw)

    def test_go_failure_classes_include_no_names_paths_or_test_bodies(self):
        report = signals.counts(b'panic: runtime error: index out of range\n'
                                b'--- FAIL: sensitiveTest (0.01s)\n'
                                b'wrong: missing go.sum entry for module sensitivePackage\n'
                                b'listen tcp: lookup localhost: no such host\n')
        self.assertEqual(report['panic'], 1)
        self.assertEqual(report['go_failed'], 1)
        self.assertEqual(report['go_dependency'], 1)
        self.assertEqual(report['dns'], 1)
        self.assertNotIn('sensitive', str(report))

    def test_only_the_failed_reference_on_the_designated_final_slot(self):
        self.simulate('T1', 'oracle')
        with self.assertRaises(ValueError):
            self.simulate('T2', 'oracle')

    def test_only_nop_in_an_unscored_instrumented_guest(self):
        self.simulate('V1', 'nop')

    def simulate(self, slot, mode):
        import runner_commit
        runner = probe.runner
        self.enterContext(patch.object(probe, 'require_guest'))
        self.enterContext(patch.object(runner.grader, 'validate'))
        self.enterContext(patch.object(runner, 'provision', return_value=('cache', 'archive')))
        job = self.enterContext(patch.object(runner.grader, 'job', return_value=b'original verifier\n'))
        self.enterContext(patch.object(runner, 'initrd', return_value='b'*64))
        self.enterContext(patch.object(runner.workspace, 'check_disk'))
        self.enterContext(patch.object(runner.runner_grade, 'execute',
                                       return_value=b'SIGNALS {"verifier":{"bytes":0}}\n'))
        boot = self.enterContext(patch.object(runner_commit, '_boot'))
        self.enterContext(patch.object(runner.grader, 'receipt', return_value={'agent': mode}))
        with tempfile.TemporaryDirectory() as tmp:
            result = json.loads(probe.measure(Path(tmp), dict(slot=slot, disk=dict(bytes=512))))
            self.assertTrue(result['diagnostic'])
            self.assertNotIn('rows', result)
            self.assertTrue(boot.call_args.args[2].startswith(b'original verifier\nbase64 '))
            self.assertEqual(job.call_count, 1)
            self.assertEqual(job.call_args.args[-1], mode)
            self.assertEqual(result[mode]['agent'], mode)
            self.assertNotIn('commit', result)

    def test_public_overlay_is_diagnostic_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runner_export.probe(root)
            self.assertEqual(sorted(p.name for p in root.rglob('*') if p.is_file()),
                             ['grade_signals.py', 'heldout_link.py', 'runner_probe.py'])
            text = (root/'benchmarks/clients/heldout_link.py').read_text()
            self.assertIn('import runner_probe as runner_holdout', text)
            self.assertNotIn('import runner_holdout', text)


if __name__ == '__main__':
    unittest.main()
