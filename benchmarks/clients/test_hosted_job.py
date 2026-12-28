"""Offline job checks against a tiny in-memory Git history. Never push or write a workflow."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hosted_job as job

A, B, C = ('1'*40, '2'*40, '3'*40)
PIN, NEXT = '1'*64, '2'*64
FIXTURE = b'''name: HTTPX native rehearsal
branches: [bench/r34-controls-01]
github.actor == 'husleng24' && github.event.before == 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
github.ref == 'refs/heads/bench/r34-controls-01'
timeout-minutes: 45
      - name: Prepare disposable test identity and fixed endpoint
  "$root" --slot D1 --client mu-a --run "$GITHUB_RUN_ID" --pin '''+b'a'*64+b'''
Await one rehearsal and the independent grader
for i in {1..950}; do
Publish only synthetic receipt
Clear temporary test files
'''


class HostedJob(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(job, 'BASE', A))
        self.enterContext(patch.object(job, '_git', side_effect=self.git))
        self.files = {A: FIXTURE}
        self.parents = {B: A, C: B}
        self.tree = {}
        self.enterContext(patch.object(job, 'VALIDATION', {'B': job._tree(A), 'C': b'c'*32}))

    def git(self, *args):
        if args[0] == 'cat-file':
            commit, name = args[-1].split(':')
            self.assertEqual(name, '.github/workflows/deep-swe.yml')
            return self.files[commit]
        if args[0] == 'ls-tree':
            rev = args[-1]
            other = self.tree.get(rev, b'100644 blob '+A.encode()+b'\tmodule.py\0')
            return (b'040000 tree '+rev.encode()+b'\t.github\0'
                    b'040000 tree '+rev.encode()+b'\t.github/workflows\0'
                    b'100644 blob '+rev.encode()+b'\t.github/workflows/deep-swe.yml\0'+other)
        self.assertEqual(args[0], 'log')
        rev = args[-2]
        self.assertEqual(args[-1], '^'+A)
        rows = []
        while rev in self.parents:
            rows.append(rev+' '+rev+' '+self.parents[rev])
            rev = self.parents[rev]
        return ('\n'.join(rows)+'\n').encode()

    def test_render_and_verify_two_successive_identity_changes(self):
        self.files[B] = job.render(A, PIN, 'D1', 'mu-a')
        self.files[C] = job.render(B, NEXT, 'D2', 'mu-b')
        data = self.files[C].decode()
        self.assertIn('name: Native diagnostic trial', data)
        self.assertIn('timeout-minutes: 255', data)
        self.assertIn('{1..13600}', data)
        self.assertIn('Await one trial and the independent grader', data)
        self.assertIn('Publish only redacted receipt', data)
        self.assertIn('--slot D2 --client mu-b', data)
        self.assertIn('--pin '+NEXT, data)
        report = job.verify(C, NEXT, 'D2', 'mu-b')
        self.assertEqual([report[k] for k in ('base', 'before', 'head', 'branch')],
                         [A, B, C, 'bench/r34-controls-01'])

    def check_delivery_build(self, parent, build):
        # A verified offline commit cannot admit a client, replace a
        # previously consumed pin or supply a different product tree.
        with patch.object(job, 'DELIVERY_BUILD', (parent, build, build)):
            with self.assertRaises(ValueError):
                job.verify(build, 'ac'*32, 'T2', 'pi', version='B')
            with self.assertRaises(ValueError):
                job.render(build, '9'*64, 'T2', 'pi')
            next_head = 'bc'*20
            with patch.dict(self.parents, {next_head: build}), patch.dict(self.tree), patch.dict(self.files):
                self.files[next_head] = job.render(build, 'ac'*32, 'T2', 'pi')
                self.tree[next_head] = self.tree[build]
                job.verify(next_head, 'ac'*32, 'T2', 'pi', version='B')
                self.tree[next_head] = b'100644 blob '+build.encode()+b'\tdifferent.py\0'
                with self.assertRaises(ValueError):
                    job.verify(next_head, 'ac'*32, 'T2', 'pi', version='B')
        with patch.object(job, 'DELIVERY_BUILD', (parent, build, parent)), self.assertRaises(ValueError):
            job.render(build, 'ac'*32, 'T2', 'pi')

    def test_other_paths_modes_and_history_are_frozen(self):
        self.files[B] = job.render(A, PIN, 'D1', 'mu-a')
        self.files[C] = job.render(B, NEXT, 'D2', 'mu-b')
        for bad in (b'', b'100755 blob '+A.encode()+b'\tmodule.py\0',
                    b'100644 blob '+B.encode()+b'\tmodule.py\0', b'040000 tree '+A.encode()+b'\textra\0'):
            with patch.dict(self.tree, {B: bad}), self.assertRaises(ValueError):
                job.verify(C, NEXT, 'D2', 'mu-b')
        for parent in (A, A+' '+B, 'f'*40):
            with patch.dict(self.parents, {C:parent}), self.assertRaises(ValueError):
                job.verify(C, NEXT, 'D2', 'mu-b')

    def test_transport_only_at_reviewed_parent(self):
        self.files[B] = job.render(A, PIN, 'D1', 'mu-a')
        self.tree[B] = b'100644 blob '+B.encode()+b'\tmodule.py\0'
        with patch.object(job, 'PARTS_TREE', job._tree(B)):
            with self.assertRaises(ValueError):
                job.verify(B, PIN, 'D1', 'mu-a')
            with patch.object(job, 'BEFORE_PARTS', A):
                job.verify(B, PIN, 'D1', 'mu-a')
                self.files[C] = job.render(B, NEXT, 'D2', 'mu-a')
                with self.assertRaises(ValueError):
                    job.verify(C, NEXT, 'D2', 'mu-a')

    def test_first_database_job_requires_the_pinned_receipt_change_once(self):
        self.files[B] = job.render(A, PIN, 'D3', 'mu-a')
        with self.assertRaises(ValueError):
            job.verify(B, PIN, 'D3', 'mu-a')
        self.tree[B] = b'100644 blob '+B.encode()+b'\tmodule.py\0'
        with patch.object(job, 'DATABASE_TREE', job._tree(B)):
            job.verify(B, PIN, 'D3', 'mu-a')
            self.files[C] = job.render(B, NEXT, 'D1', 'mu-b')
            with self.assertRaises(ValueError):
                job.verify(C, NEXT, 'D1', 'mu-b')
            self.tree[C] = self.tree[B]
            job.verify(C, NEXT, 'D1', 'mu-b')

    def test_wrong_selection_extra_steps_and_repeated_pin(self):
        self.enterContext(patch.object(job, 'DATABASE_TREE', job._tree(A)))
        self.files[B] = job.render(A, PIN, 'D3', 'mu-b')
        for args in [(B, NEXT, 'D3', 'mu-b'), (B, PIN, 'D1', 'mu-b'), (B, PIN, 'D3', 'mu-a'),
                     (A, PIN, 'D3', 'mu-b')]:
            with self.assertRaises(ValueError):
                job.verify(*args)
        with self.assertRaises(ValueError):
            job.render(B, PIN, 'D2', 'mu-a')
        self.files[B] += b'new step'
        with self.assertRaises(ValueError):
            job.verify(B, PIN, 'D3', 'mu-b')

    def test_calibration_uses_only_tools_after_the_reviewed_transition(self):
        base = FIXTURE.replace(b'  "$root"', b'benchmarks/clients/native_runner.py\n  "$root"')
        self.files[A] = base
        with self.assertRaises(ValueError):
            job.render(A, PIN, 'V1', 'calibration')
        with patch.object(job, 'BEFORE_CACHE', A), patch.object(job, 'CACHE_TREE', job._tree(B)):
            self.files[B] = job.render(A, PIN, 'D3', 'mu-a')
            raw = self.files[C] = job.render(B, NEXT, 'V1', 'calibration')
            self.assertIn(b'benchmarks/clients/heldout_link.py', raw)
            self.assertIn(b'Await one calibration and the independent grader', raw)
            self.assertIn(b'--slot V1 --run', raw)
            self.assertIn(b'runner_cache.py "$RUNNER_TEMP/mu-public" tools', raw)
            self.assertEqual(raw.count(b'actions/cache/'), 2)
            for token in (b'--client', b'native_runner', b'@SLOT@', b'public disk', b'inputs.disk',
                          b'mu-public/V1', b'mu-public-disk', b'steps.disk'):
                self.assertNotIn(token, raw)
            job.verify(C, NEXT, 'V1', 'calibration')
            for slot in ('D1', 'V4', 'T0'):
                with self.assertRaises(ValueError):
                    job.render(B, NEXT, slot, 'calibration')
            self.files[C] = raw.replace(b'mu-public/tools', b'mu-public/V1')
            with self.assertRaises(ValueError):
                job.verify(C, NEXT, 'V1', 'calibration')

    def test_assigned_native_job_reuses_only_tools_and_waits_for_preparation(self):
        for slot in ('V2', 'T3'):
            with self.assertRaises(ValueError):
                job.render(A, NEXT, slot, 'mu-b')
            with patch.object(job, 'BEFORE_CACHE', A), patch.object(job, 'CACHE_TREE', job._tree(B)):
                self.files[B] = job.render(A, PIN, 'D3', 'mu-a')
                raw = self.files[C] = job.render(B, NEXT, slot, 'mu-b')
                self.assertIn(b'--slot '+slot.encode()+b' --client mu-b', raw)
                self.assertIn(b'Await one trial and the independent grader', raw)
                self.assertIn(b'{1..14900}', raw)
                self.assertIn(b'runner_cache.py "$RUNNER_TEMP/mu-public" tools', raw)
                self.assertEqual(raw.count(b'actions/cache/'), 2)
                self.assertNotIn(b'mu-public-disk', raw)
                self.assertNotIn(b'mu-public/'+slot.encode(), raw)
                job.verify(C, NEXT, slot, 'mu-b', version='B')
                self.files[C] = raw.replace(b'14900', b'13600')
                with self.assertRaises(ValueError):
                    job.verify(C, NEXT, slot, 'mu-b', version='B')

    def test_reusing_mu_b_requires_the_correct_complete_validation_tree(self):
        d, e = '4'*40, '5'*40
        self.parents.update({d: C, e: d})
        self.tree[C] = b'100644 blob '+C.encode()+b'\tmodule.py\0'
        self.tree[d] = b'100644 blob '+d.encode()+b'\tmodule.py\0'
        with patch.object(job, 'BEFORE_CACHE', A), patch.object(job, 'CACHE_TREE', job._tree(B)), \
                patch.object(job, 'VALIDATION', {'B': job._tree(C), 'C': job._tree(d)}):
            self.files[B] = job.render(A, PIN, 'D3', 'mu-a')
            self.files[C] = job.render(B, NEXT, 'V1', 'mu-b')
            self.assertEqual(job.verify(C, NEXT, 'V1', 'mu-b', version='B')['product'], 'B')
            for other in ('C', None, 'A'):
                with self.assertRaises(ValueError):
                    job.verify(C, NEXT, 'V1', 'mu-b', version=other)
            self.files[d] = job.render(C, '3'*64, 'V1', 'mu-b')
            self.assertEqual(job.verify(d, '3'*64, 'V1', 'mu-b', version='C')['product'], 'C')
            self.files[e] = job.render(d, '4'*64, 'V2', 'mu-b')
            with self.assertRaises(ValueError):
                job.verify(e, '4'*64, 'V2', 'mu-b', version='C')
            self.tree[e] = self.tree[d]
            self.files[e] = job.render(d, '4'*64, 'D3', 'mu-b')
            with self.assertRaises(ValueError):
                job.verify(e, '4'*64, 'D3', 'mu-b')

    def test_diagnostic_tree_never_becomes_a_paid_launch_or_a_final_tree(self):
        self.files[A] = FIXTURE.replace(b'  "$root"', b'benchmarks/clients/native_runner.py\n  "$root"')
        self.tree[C] = b'100644 blob '+C.encode()+b'\tprobe.py\0'
        with patch.object(job, 'BEFORE_CACHE', A), patch.object(job, 'CACHE_TREE', job._tree(B)), \
                patch.object(job, 'PROBE', job._tree(C)):
            self.files[B] = job.render(A, PIN, 'D3', 'mu-a')
            self.files[C] = job.render(B, NEXT, 'V1', 'calibration')
            report = job.verify(C, NEXT, 'V1', 'calibration')
            self.assertTrue(report['diagnostic'])
            self.assertNotIn('product', report)
            d = '4'*40
            self.parents[d] = C
            self.tree[d] = b'100644 blob '+d.encode()+b'\tnew.py\0'
            with patch.object(job, 'AFTER_PROBE', C), patch.object(job, 'RECHECK', {'B': job._tree(d)}):
                self.files[d] = job.render(C, '3'*64, 'V1', 'calibration')
                self.assertEqual(job.verify(d, '3'*64, 'V1', 'calibration')['product'], 'B')
                self.tree.pop(d)
                with self.assertRaises(ValueError):
                    job.verify(d, '3'*64, 'V1', 'calibration')
            for slot, client in [('V1', 'mu-b'), ('V2', 'calibration'), ('T1', 'calibration')]:
                self.files[C] = job.render(B, NEXT, slot, client)
                with self.assertRaises(ValueError):
                    job.verify(C, NEXT, slot, client, version='B')

    def test_final_product_cannot_change_or_go_back_to_validation(self):
        d, e = '4'*40, '5'*40
        self.parents.update({d: C, e: d})
        self.tree[d] = b'100644 blob '+d.encode()+b'\tmodule.py\0'
        with patch.object(job, 'BEFORE_CACHE', A), patch.object(job, 'CACHE_TREE', job._tree(B)), \
                patch.object(job, 'VALIDATION', {'B': job._tree(C), 'C': job._tree(d)}):
            self.files[B] = job.render(A, PIN, 'D3', 'mu-a')
            self.files[C] = job.render(B, NEXT, 'V3', 'mu-b')
            self.files[d] = job.render(C, '3'*64, 'T1', 'mu-b')
            self.assertEqual(job.verify(d, '3'*64, 'T1', 'mu-b', version='C')['product'], 'C')
            for version in ('F', None, 'B'):
                with self.assertRaises(ValueError):
                    job.verify(d, '3'*64, 'T1', 'mu-b', version=version)
            self.files[e] = job.render(d, '4'*64, 'T2', 'mu-b')
            with self.assertRaises(ValueError):
                job.verify(e, '4'*64, 'T2', 'mu-b', version='B')
            self.tree[e] = self.tree[d]
            job.verify(e, '4'*64, 'T2', 'mu-b', version='C')
            self.files[e] = job.render(d, '4'*64, 'V3', 'mu-b')
            with self.assertRaises(ValueError):
                job.verify(e, '4'*64, 'V3', 'mu-b', version='C')

    def test_only_the_reviewed_offline_build_can_switch_product_trees(self):
        self.tree[C] = b'100644 blob '+B.encode()+b'\tcandidate.c\0'
        with patch.object(job, 'BEFORE_CACHE', A), patch.object(job, 'CACHE_TREE', job._tree(B)), \
                patch.object(job, 'C_BUILD', C), patch.object(job, 'BEFORE_C_BUILD', B):
            self.files[B] = job.render(A, PIN, 'D3', 'mu-a')
            self.files[C] = b'offline only'
            with self.assertRaises(ValueError):
                job.render(C, NEXT, 'D1', 'mu-b')
            with patch.object(job, 'C_TREE', job._tree(C)):
                with self.assertRaises(ValueError):
                    job.verify(C, NEXT, 'D1', 'mu-b')
                with self.assertRaises(ValueError):
                    job.render(C, PIN, 'D1', 'mu-b')
                next_job = '4'*40
                self.parents[next_job] = C
                self.tree[next_job] = self.tree[C]
                self.files[next_job] = job.render(C, NEXT, 'D1', 'mu-b')
                job.verify(next_job, NEXT, 'D1', 'mu-b')
                self.tree[next_job] = b''
                with self.assertRaises(ValueError):
                    job.verify(next_job, NEXT, 'D1', 'mu-b')

    def test_cache_requires_one_exact_transition_and_only_preparation_paths(self):
        self.files[B] = job.render(A, PIN, 'D2', 'mu-a')
        self.tree[C] = b'100644 blob '+B.encode()+b'\tcache.py\0'
        with patch.object(job, 'BEFORE_CACHE', B), patch.object(job, 'CACHE_TREE', job._tree(C)):
            raw = job.render(B, NEXT, 'D3', 'mu-a')
            self.assertNotIn(b'actions/cache/', self.files[B])
            self.assertEqual(raw.count(b'actions/cache/'), 4)
            self.assertEqual(raw.count(b'/mu-public/D3'), 2)
            self.assertLess(raw.rindex(b'actions/cache/save'), raw.index(b'Prepare disposable test identity'))
            self.assertIn(b'--prepared "$RUNNER_TEMP/mu-public"', raw)
            self.files[C] = raw
            job.verify(C, NEXT, 'D3', 'mu-a')
            self.files[C] = raw.replace(b'/mu-public/D3', b'/mu-public')
            with self.assertRaises(ValueError):
                job.verify(C, NEXT, 'D3', 'mu-a')

    def test_three_client_transition_only_after_validation_and_fixed_through_grading(self):
        self.files[A] = FIXTURE.replace(b'  "$root"', b'benchmarks/clients/native_runner.py\n  "$root"')
        self.tree[C] = b'100644 blob '+C.encode()+b'\tprobe.py\0'
        d, e, f, g = (str(i)*40 for i in range(4, 8))
        offline = '8'*40
        self.parents.update({d: C, offline: d, e: offline, f: e, g: f})
        self.tree[offline] = b'100644 blob '+offline.encode()+b'\tmatrix.py\0'
        self.tree[d] = b'100644 blob '+d.encode()+b'\tmodule.py\0'
        self.tree[e] = self.tree[f] = self.tree[g] = b'100644 blob '+e.encode()+b'\tmodule.py\0'
        with patch.object(job, 'BEFORE_CACHE', A), patch.object(job, 'CACHE_TREE', job._tree(B)), \
                patch.object(job, 'PROBE', job._tree(C)), patch.object(job, 'AFTER_PROBE', C), \
                patch.object(job, 'RECHECK', {'B': b'b'*32, 'C': job._tree(d)}), \
                patch.object(job, 'MATRIX', {'B': job._tree(offline), 'C': b'9'*32}), \
                patch.object(job, 'FINAL', {'B': job._tree(e), 'C': b'c'*32}):
            self.files[B] = job.render(A, PIN, 'D3', 'mu-a')
            self.files[C] = job.render(B, NEXT, 'V1', 'calibration')
            for slot in ('V1', 'V3'):
                self.files[d] = job.render(C, '3'*64, slot, 'mu-b')
                if slot == 'V1':
                    with self.assertRaises(ValueError):
                        job.render_matrix(d)
            raw = self.files[offline] = job.render_matrix(d)
            for secret in (b'--pin', b'--slot', b'cloudflared', b'mu-public-disk'):
                self.assertNotIn(secret, raw)
            self.assertIn(b'tests/guest/amd64/matrix.py', raw)
            self.assertTrue(job.verify_matrix(offline, 'B')['offline'])
            with self.assertRaises(ValueError):
                job.verify_matrix(offline, 'C')
            with self.assertRaises(ValueError):
                job.verify(offline, '3'*64, 'V3', 'mu-b', version='C')
            with patch.dict(self.files, {offline: raw+b'\n'}), self.assertRaises(ValueError):
                job.verify_matrix(offline, 'B')
            with self.assertRaises(ValueError):
                job.render(offline, NEXT, 'D1', 'pi')
            self.files[e] = job.render(offline, '4'*64, 'D1', 'pi')
            with patch.dict(job.MATRIX, B=b'9'*32, C=job._tree(offline)), self.assertRaises(ValueError):
                job.verify(e, '4'*64, 'D1', 'pi', version='B')
            for bad in (None, 'C'):
                with self.assertRaises(ValueError):
                    job.verify(e, '4'*64, 'D1', 'pi', version=bad)
            self.assertTrue(job.verify(e, '4'*64, 'D1', 'pi', version='B')['control'])
            with patch.dict(job.PRIOR_CLIENTS, {e: ('mu-b', job._tree(e))}), patch.dict(self.files):
                self.files[e] = job.render(offline, '4'*64, 'D1', 'mu-b')
                with self.assertRaises(ValueError):
                    job.verify(e, '4'*64, 'D1', 'mu-b', version='B')
                with self.assertRaises(ValueError):
                    job.render(e, '4'*64, 'D1', 'mu-b')
                self.files[f] = job.render(e, '5'*64, 'D1', 'mu-b')
                self.assertTrue(job.verify(f, '5'*64, 'D1', 'mu-b', version='B')['control'])
                with patch.dict(job.PRIOR_CLIENTS, {e: ('mu-b', b'x'*32)}), self.assertRaises(ValueError):
                    job.verify(f, '5'*64, 'D1', 'mu-b', version='B')
            self.files[f] = job.render(e, '5'*64, 'D1', 'codex')
            job.verify(f, '5'*64, 'D1', 'codex', version='B')
            with patch.dict(job.CODEX_DIAGNOSTICS, {e: job._tree(f)}), patch.dict(self.files):
                self.assertTrue(job.verify(f, '5'*64, 'D1', 'codex', version='B')['diagnostic'])
                self.files[f] = job.render(e, '5'*64, 'T1', 'codex')
                with self.assertRaises(ValueError):
                    job.verify(f, '5'*64, 'T1', 'codex', version='B')
            self.files[f] = job.render(e, '5'*64, 'T1', 'calibration')
            self.assertNotIn('mu-public-disk', self.files[f].decode())
            job.verify(f, '5'*64, 'T1', 'calibration', version='B')
            with patch.dict(job.GRADER_DIAGNOSTICS, {f: job._tree(g)}), patch.dict(self.files):
                self.files[g] = job.render(f, '6'*64, 'T1', 'calibration')
                self.assertTrue(job.verify(g, '6'*64, 'T1', 'calibration', version='B')['diagnostic'])
                for slot, client in [('T1', 'mu-b'), ('T1', 'codex'), ('T2', 'calibration')]:
                    self.files[g] = job.render(f, '6'*64, slot, client)
                    with self.assertRaises(ValueError):
                        job.verify(g, '6'*64, slot, client, version='B')
                self.files[g] = job.render(f, '6'*64, 'T1', 'calibration')
                with patch.dict(job.GRADER_DIAGNOSTICS, {f: b'k'*32}), self.assertRaises(ValueError):
                    job.verify(g, '6'*64, 'T1', 'calibration', version='B')
            with patch.dict(job.GRADER_DIAGNOSTICS, {f: job._tree(g)}), patch.dict(self.files):
                self.files[g] = job.render(f, '6'*64, 'T1', 'calibration')
                corrected, following = '9'*40, 'e'*40
                self.parents.update({corrected:g, following:corrected})
                self.tree[corrected] = b'100644 blob '+corrected.encode()+b'\tgrade.py\0'
                self.tree[following] = self.tree[corrected]
                with patch.object(job, 'RECLAIM_FROM', g), patch.object(job, 'T1_GRADER', job._tree(corrected)):
                    self.files[corrected] = job.render(g, '7'*64, 'T1', 'mu-b')
                    with self.assertRaises(ValueError):
                        job.verify(corrected, '7'*64, 'T1', 'mu-b', version='B')
                    self.files[corrected] = job.render(g, '7'*64, 'T1', 'calibration')
                    job.verify(corrected, '7'*64, 'T1', 'calibration', version='B')
                    for role in ('mu-b', 'pi', 'codex'):
                        self.files[following] = job.render(corrected, '8'*64, 'T1', role)
                        job.verify(following, '8'*64, 'T1', role, version='B')
                    with patch.dict(job.BATCH_PROBES, {corrected: job._tree(e)}):
                        self.files[following] = job.render(corrected, '8'*64, 'D1', 'codex')
                        with self.assertRaises(ValueError):
                            job.verify(following, '8'*64, 'D1', 'codex', version='B')
                        self.tree[following] = self.tree[e]
                        self.assertTrue(job.verify(following, '8'*64, 'D1', 'codex', version='B')['diagnostic'])
                        after, final = 'ab'*20, 'cd'*20
                        self.parents.update({after: following, final: after})
                        self.tree[after] = b'100644 blob '+after.encode()+b'\tbridge.py\0'
                        self.tree[final] = self.tree[e]
                        with patch.object(job, 'BATCH_FROM', following), \
                             patch.object(job, 'T1_BATCH', job._tree(after)), \
                             patch.object(job, 'BATCH', job._tree(d)):
                            self.files[after] = job.render(following, '9'*64, 'T1', 'codex')
                            result = job.verify(after, '9'*64, 'T1', 'codex', version='B')
                            self.assertEqual(result['batch_tree_sha256'], job._tree(after).hex())
                            self.check_delivery_build(after, final)
                            self.files[final] = job.render(after, 'ac'*32, 'T2', 'pi')
                            job.verify(final, 'ac'*32, 'T2', 'pi', version='B')
                            self.files[final] = job.render(after, 'ac'*32, 'T2', 'codex')
                            with self.assertRaises(ValueError):
                                job.verify(final, 'ac'*32, 'T2', 'codex', version='B')
                            self.tree[final] = self.tree[d]
                            job.verify(final, 'ac'*32, 'T2', 'codex', version='B')
                            self.tree[after] = self.tree[corrected]
                            with self.assertRaises(ValueError):
                                job.verify(after, '9'*64, 'T1', 'codex', version='B')
                        self.files[following] = job.render(corrected, '8'*64, 'D1', 'pi')
                        with self.assertRaises(ValueError):
                            job.verify(following, '8'*64, 'D1', 'pi', version='B')
                        self.tree[following] = self.tree[corrected]
                    self.files[following] = job.render(corrected, '8'*64, 'T2', 'pi')
                    with self.assertRaises(ValueError):
                        job.verify(following, '8'*64, 'T2', 'pi', version='B')
                    self.tree[following] = self.tree[e]
                    job.verify(following, '8'*64, 'T2', 'pi', version='B')
                    self.files[following] = job.render(corrected, '8'*64, 'T1', 'pi')
                    with self.assertRaises(ValueError):
                        job.verify(following, '8'*64, 'T1', 'pi', version='B')
            for client in ('pi', 'codex', 'mu-b'):
                self.files[g] = job.render(f, '6'*64, 'T1', client)
                self.assertNotIn('mu-public-disk', self.files[g].decode())
                job.verify(g, '6'*64, 'T1', client, version='B')
                self.files[g] = job.render(f, '6'*64, 'D1', client)
                with self.assertRaises(ValueError):
                    job.verify(g, '6'*64, 'D1', client, version='B')
            for slot in ('V1', 'D2'):
                with self.assertRaises(ValueError):
                    job.render(e, '7'*64, slot, 'codex')

    def test_unregistered_inputs(self):
        for args in [(A, PIN+'\n', 'D1', 'mu-a'), ('HEAD', PIN, 'D1', 'mu-a'),
                     (A, PIN, 'V1', 'mu-a'), (A, PIN, 'D2', 'mu-c')]:
            with self.assertRaises(ValueError):
                job.render(*args)


if __name__ == '__main__':
    unittest.main()
