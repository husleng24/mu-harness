"""Replay the published offline fixtures as test inputs only. Never claim a fresh product run."""
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import final_matrix as final

d, v, matrix = final.d, final.v, final.matrix


class Tests(unittest.TestCase):
    def test_checks_coverage_and_status(self):
        inventory = b'{"tests":[{"name":"tool"}]}'
        xml = b'<testsuite><testcase name="tool" status="run"/></testsuite>'
        self.assertEqual(final.junit(inventory, io.BytesIO(xml)), ['tool'])
        for changed in [xml.replace(b'run', b'notrun'), xml.replace(b'tool', b'old'),
                        xml.replace(b'/>', b'><skipped/></testcase>')]:
            with self.assertRaises(ValueError):
                final.junit(inventory, io.BytesIO(changed))

    def test_fail_closed_on_missing_and_duplicate_rows(self):
        rows = ['1/2 Test  #2: beta .... Passed  1.23 sec', '2/2 Test #1: alpha .... Passed  0.10 sec',
                'CTEST_VERIFIED 2 '+v.sha(b'alpha\nbeta\n')]
        self.assertEqual(final.ctest(rows), ['alpha', 'beta'])
        for bad in (rows[1:], rows+rows, rows[:-1], [rows[0].replace('#2', '#1'), *rows[1:]],
                    [rows[0].replace('Passed', '***Failed'), *rows[1:]]):
            with self.assertRaises(ValueError):
                final.ctest(bad)

    def test_redacted_round_trip_including_independent_checks(self):
        prior = d.load(d.ROOT, 'evidence/b-matrix.json')['platforms']['linux']['details']
        guest = d.load(d.ROOT, 'evidence/b-guest-suites.json')['suites']
        logs = {}
        for suite in matrix.SUITES:
            log = ['Linux (none) 6.12 #1-Alpine SMP x86_64 Linux', 'glibc 2.41',
                   'NoNewPrivs:\t1', 'uid=1000(mu) gid=1000(mu) groups=1000(mu)']
            log += ['SOURCE_VERIFIED 0 '+v.sha(b'{}')]*2
            if suite in final.SUITES:
                log += ['1/1 Test #1: tool .... Passed  1.21 sec', 'CTEST_VERIFIED 1 '+v.sha(b'tool\n'),
                        'NEEDED Shared library: [libasan.so.8]', 'NEEDED Shared library: [libubsan.so.1]']
                if suite == 'baseline':
                    log += [v.sha(b'example')+'  /tmp/build/mu', *prior['release']['minimal'],
                            'CLI source help=0 update=1', 'PROBE default=0 custom=0']
                    for arm in ('decision', 'keep'):
                        log += [arm+' offline decisions=4 completed=True approved=True bytes=True readback=True',
                                arm+' independent_checks=2']
                    log += [v.canonical(row) for key in [*v.LONG, 'chat_smoke'] for row in prior[key]]
                    log += ['All trial tables, interruption inventories and long-task receipts match.',
                            'Ran 22 tests in 0.01s', 'OK']
            else:
                log += ['PASS '+s for s in guest[suite]['passed']]
                log += guest[suite].get('self_build', [])
                for entry in guest[suite].get('receipts', []):
                    fields = dict(entry)
                    log.append('supervisor '+fields.pop('profile')+' '+repr(fields))
            log += ['pids.peak', '12', 'memory.peak', '3000', 'populated 0', 'frozen 0', 'GUEST_EXIT=0']
            row = matrix.summary('\r\n'.join(log).encode(), 0)
            row.update(suite=suite, commit='synthetic', source_sha256=v.sha(b'{}'), initrd_sha256=v.object_digest(suite),
                       accelerator='kvm', arch='x86_64')
            logs[suite+'.json'] = row
        with patch.object(d, 'load', side_effect=lambda _, name: logs[name]):
            result = final.guest_checks(None, 'synthetic', {})
            for key in ['environment_pair', *v.LONG, 'chat_smoke']:
                self.assertEqual(result[key], prior[key])
            for name in v.CTEST[1:]:
                v.check_control({'inventory': {}}, 'R41/F/linux', name, result[name])
            lines = logs['repository-store.json']['observed']
            for field in ('PASS publish-fault', 'self-build files=42 decisions=5 approved=4'):
                with patch.dict(logs['repository-store.json'], observed=[s for s in lines if s != field]):
                    with self.assertRaises(ValueError):
                        final.guest_checks(None, 'synthetic', {})
            logs['baseline.json']['observed'].remove('keep independent_checks=2')
            with self.assertRaises(ValueError):
                final.guest_checks(None, 'synthetic', {})


if __name__ == '__main__':
    unittest.main()
