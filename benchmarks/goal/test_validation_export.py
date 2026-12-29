"""Check the assignment-free publication boundary without any remote Git history."""
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import runner_export
from clients import hosted_job


class ValidationExport(unittest.TestCase):
    def test_client_image_uses_only_the_public_snapshot_without_git_or_private_manifest(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(hosted_job, '_git', return_value=b'fixture'):
            root = Path(tmp)
            runner_export.clients(root, 'B')
            folder = root/'benchmarks/clients'
            for name in ('CMakeLists.txt', 'submission.c', 'attempt.c'):
                (folder/name).write_bytes(b'control')
            def snapshot(revision, case):
                self.assertEqual((revision, case), ('1'*40, 'clean'))
                return {'app/a.c': (0o100644, b'from public archive')}
            archive = SimpleNamespace(revisions=lambda: {'mu-b': '1'*40}, snapshot=snapshot)
            files = {}
            with patch.dict(sys.modules, public_sources=archive), patch.object(sys, 'path', sys.path.copy()):
                module = runpy.run_path(str(folder/'preflight.py'))
                module['probes'](SimpleNamespace(add=lambda name, mode, raw: files.update({name: raw})))
            self.assertEqual(files['source/mu-b/app/a.c'], b'from public archive')

    def test_t1_changes_only_the_two_grader_sources(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(hosted_job, '_git', return_value=b'fixture'):
            normal, updated = Path(tmp)/'original', Path(tmp)/'updated'
            runner_export.clients(normal, 'B')
            runner_export.clients(updated, 'B', reclaim=True)
            def items(path):
                return {str(f.relative_to(path)): f.read_bytes() for f in path.rglob('*') if f.is_file()}
            a, b = items(normal), items(updated)
            self.assertEqual(a.keys(), b.keys())
            self.assertEqual({k for k in a if a[k] != b[k]},
                             {'benchmarks/goal/grade.py', 'benchmarks/goal/heldout_grade.py'})

    def test_batch_diagnostic_changes_only_codex_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(hosted_job, '_git', return_value=b'fixture'):
            for reclaim in (False, True):
                normal, updated = (Path(tmp)/(key+str(reclaim)) for key in ('original', 'batch'))
                runner_export.clients(normal, 'B', reclaim=reclaim)
                runner_export.clients(updated, 'B', reclaim=reclaim, batch=True)
                def items(folder):
                    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob('*') if p.is_file()}
                a, b = items(normal), items(updated)
                self.assertEqual(a.keys(), b.keys())
                self.assertEqual([str(k) for k in a if a[k] != b[k]], ['benchmarks/clients/codex_bridge.py'])

    def test_swapping_versions_changes_only_the_inventory_and_three_product_files(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(hosted_job, '_git') as git:
            git.side_effect = lambda *args: args[-1].encode()
            copies = []
            for version in 'BC':
                folder = Path(tmp)/version
                runner_export.validation(folder, version)
                files = {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob('*') if p.is_file()}
                self.assertEqual(len(files), 13)
                for name, raw in files.items():
                    self.assertTrue(name.startswith('benchmarks/'))
                    if name == 'benchmarks/goal/catalog.py':
                        self.assertIn(b'def describe(', raw)
                        self.assertNotIn(b'holdout.json', raw)
                        self.assertNotIn(b'grader_input', raw)
                    elif name in ('benchmarks/goal/grade.py', 'benchmarks/goal/heldout_grade.py'):
                        self.assertEqual(raw, ('fa32611d0a53ccb129d9ee507128a416f7691441:'+name).encode())
                    elif name == 'benchmarks/clients/native_link.py':
                        self.assertEqual(raw, ('944df67fa84e8ece22020eb9c3fb4e8b89bbcc69:'+name).encode())
                    elif name in ('benchmarks/clients/native_receipt.py', 'benchmarks/clients/native_runner.py'):
                        self.assertEqual(raw, ('49225cd8c463d19a43ded490b63245b15dd1f6bc:'+name).encode())
                    elif name.startswith('benchmarks/clients/sources'):
                        build = hosted_job.BEFORE_C_BUILD if version == 'B' else hosted_job.C_BUILD
                        self.assertEqual(raw, (build+':'+name).encode())
                    else:
                        self.assertIn(name.split('/')[-1], {
                            'heldout_link.py',
                            'runner_cache.py', 'grade.py', 'heldout_grade.py', 'runner_holdout.py'})
                copies.append(files)
            a, b = copies
            self.assertEqual(a.keys(), b.keys())
            self.assertEqual({k for k in a if a[k] != b[k]}, {
                'benchmarks/clients/sources.json', 'benchmarks/clients/sources/mu-b/app/coding/submission.c',
                'benchmarks/clients/sources/mu-b/app/coding/submission.h', 'benchmarks/clients/sources/mu-b/app/options.c'})
            self.assertEqual(git.call_count, 18)
            with self.assertRaises(ValueError):
                runner_export.validation(Path(tmp)/'invalid', 'F')


if __name__ == '__main__':
    unittest.main()
