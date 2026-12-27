"""No credentials, network, real tasks or provider calls."""
import copy
import json
import multiprocessing
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_goal as v
from goal import journal, seal, inventory

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / 'docs/acceptance/r34-r41/manifest.json'


def sample():
    manifest = json.loads(MANIFEST.read_text())
    manifest.pop("sealed_preparation", None)  # Use only the synthetic task material below.
    manifest.pop("native_builds", None)  # Replace the measured driver with a synthetic program.
    manifest.update(tasks=dict.fromkeys(v.TASKS), plan_sha256=None, amendments=[], policy=None)
    manifest['versions']['A'].update(arch='x86_64', entry='mu_submission_open/run',
                                     binary_sha256=v.object_digest('synthetic program'),
                                     driver_build_sha256=v.object_digest('synthetic driver build'))
    for n, (name, (checksum, new, old)) in enumerate(v.D.items()):
        manifest['tasks']['D'+str(n+1)] = dict(id=name, repository=('httpx', 'tengo', 'eicrud')[n],
                                                checksum=checksum, f2p_total=new, p2p_total=old,
                                                delivery='commit', **dict.fromkeys(v.TASK_DIGESTS))
    entries = []
    for index, key in enumerate(v.TASKS):
        if key[0] == 'D':
            task = manifest['tasks'][key].copy()
        else:
            task = dict(id='secret-'+key, repository='secret-repo-'+key, delivery='commit',
                        checksum=v.object_digest(key), category=seal.CATEGORIES[index % 3],
                        f2p_total=2, p2p_total=4)
        for field in v.TASK_DIGESTS:
            task[field] = v.object_digest([key, field])
        if key[0] == 'D':
            task['image_sha256'] = seal.smoke.TASKS[task['id']][1]
            pinned = json.loads(Path(__file__).with_name('source.json').read_text())['diagnostic'][task['id']]
            for field in ('start_sha256', 'verifier_sha256', 'prompt_sha256'):
                task[field] = pinned[field]
        entries.append(dict(task, approved=True, used=key[0] == 'D'))
    catalog = dict(source=seal.smoke.DEEP[0], revision=seal.smoke.DEEP[1],
                   authorization_sha256=v.object_digest('local inputs'), tasks=entries)
    return manifest, catalog


class PreparationTests(unittest.TestCase):
    def test_resume_restores_only_committed_assignments(self):
        current, inputs = sample()
        draft, _ = seal.prepare(current, inputs)
        current['sealed_preparation'] = dict(sha256=v.object_digest('observation'),
                                              tasks_sha256=v.object_digest(draft['tasks']))
        for key in v.TASKS[:3]:
            current['tasks'][key] = {k: x for k, x in draft['tasks'][key].items() if k != 'assignment_sha256'}
        draft.pop('diagnostic_calibration')
        draft.pop('approval')
        draft['versions']['A']['entry'] = None
        current_copy = copy.deepcopy(current)
        restored = seal.resume(current, draft)
        self.assertEqual(restored, dict(current, tasks=draft['tasks']))
        self.assertEqual(current, current_copy)
        restored['tasks']['V1']['id'] = 'changed'
        self.assertNotEqual(restored['tasks'], draft['tasks'])
        self.assertIsNone(restored['plan_sha256'])
        for name in ('D1', 'V1', 'T3'):
            bad = copy.deepcopy(draft)
            bad['tasks'][name]['prompt_sha256'] = v.object_digest('other')
            with self.subTest(name=name), self.assertRaises(ValueError):
                seal.resume(current, bad)
        for other in (dict(current, seed='another'), dict(current, plan_sha256='f'*64),
                      dict(current, tasks=dict(current['tasks'], V1=draft['tasks']['V1']))):
            with self.assertRaises(ValueError):
                seal.resume(other, draft)
        current['tasks']['D1']['image_sha256'] = v.object_digest('changed')
        with self.assertRaises(ValueError):
            seal.resume(current, draft)

    def test_archive_is_pinned_before_opening(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / 'changed.tar.gz'
            archive.write_bytes(b'not a tar archive')
            with self.assertRaisesRegex(ValueError, 'archive'):
                inventory.inspect(archive)

    def test_stable_anonymous_and_bound(self):
        manifest, catalog = sample()
        frozen, assignments = seal.prepare(manifest, catalog)
        catalog['tasks'].reverse()
        other, mapping = seal.prepare(manifest, catalog)
        self.assertEqual(other, frozen)
        self.assertEqual(mapping, assignments)
        self.assertNotIn('secret-', v.canonical(frozen))
        self.assertEqual(len({t['repository'] for t in assignments.values()}), 9)
        self.assertIsNone(frozen['plan_sha256'])
        for group in 'VT':
            self.assertEqual([assignments[group+str(i)]['category'] for i in (1, 2, 3)],
                             list(seal.CATEGORIES))
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / 'private'
            seal.write(dest, frozen, assignments)
            self.assertEqual(json.loads((dest / 'manifest.json').read_text()), frozen)
            self.assertNotIn('T1', json.loads((dest / 'V.json').read_text()))
            self.assertEqual(dest.stat().st_mode & 0o777, 0o700)
            with self.assertRaises(FileExistsError):
                seal.write(dest, frozen, assignments)

    def test_missing_seen_unapproved_drifted_or_duplicated_input(self):
        for i, changes in [(0, dict(image_sha256='b'*64)), (1, dict(checksum='c'*64)),
                           (2, dict(approved=False)), (2, dict(prompt_sha256='c'*64)), (3, dict(approved=False)), (4, dict(used=True)),
                           (5, dict(repository='httpx')), (6, dict(id='secret-V1')),
                           (7, dict(f2p_total=True)), (8, dict(category='other'))]:
            m, cat = sample()
            cat['tasks'][i].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                seal.prepare(m, cat)
        m, cat = sample()
        cat['revision'] = '0'*40
        with self.assertRaises(ValueError):
            seal.prepare(m, cat)

    def test_registered_slots_do_not_redraw_on_catalog_changes(self):
        m, cat = sample()
        _, selected = seal.prepare(m, cat)
        fixed = {k: t for k, t in selected.items() if k[0] in 'VT'}
        cat['tasks'].append(dict(cat['tasks'][3], id='new', repository='different', checksum='e'*64))
        _, unchanged = seal.prepare(m, cat, fixed)
        self.assertEqual(unchanged, selected)
        for change in [dict(approved=False), dict(used=True), dict(repository='mismatch'),
                       dict(category='long_chain'), dict(id='unavailable')]:
            tampered = copy.deepcopy(cat)
            row = next(t for t in tampered['tasks'] if t['id'] == fixed['V1']['id'])
            row.update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                seal.prepare(m, tampered, fixed)

    def test_exclude_entire_seen_repository(self):
        m, cat = sample()
        cat['tasks'].append(dict(cat['tasks'][3], id='other', used=True))
        with self.assertRaises(ValueError):
            seal.prepare(m, cat)


def experiment():
    manifest, catalog = sample()
    manifest, _ = seal.prepare(manifest, catalog)
    manifest['policy'] = dict(model='local-test', service='synthetic', effort='high',
                              network='offline', accelerator='tcg',
                              scope_sha256='a'*64, authorization_sha256='b'*64, toolchain_sha256='c'*64,
                              max_ms=60000, max_requests=2, trial_units=20, total_units=22,
                              rates=dict(hit=1, miss=2, output=3), cpu=2, memory_bytes=1024)
    manifest['plan_sha256'] = v.plan_digest(manifest)
    return manifest


FIRST, SECOND = v.ORDER[:2]
USAGE = dict(input=2, hit=1, miss=1, output=1, charged=6, model='local-test')


def race(folder, manifest, request, result):
    try:
        journal.Journal(folder, manifest).reserve(FIRST, request, 3, 2)
        result.put(True)
    except ValueError:
        result.put(False)


class JournalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.manifest = experiment()
        self.book = journal.create(self.folder, self.manifest)

    def windowed(self):
        folder = self.folder / 'windowed'
        folder.mkdir(mode=0o700)
        m = experiment()
        m['policy'].update(rates=dict(hit=2, miss=100, output=400),
                           reserve_rates=dict(hit=4, miss=200, output=800),
                           window=dict(start_ms=1000, end_ms=2000),
                           total_units=4000, trial_units=4000)
        m['plan_sha256'] = v.plan_digest(m)
        return folder, m, journal.create(folder, m)

    def test_windowed_high_hold_low_settlement_and_restart(self):
        folder, m, book = self.windowed()
        with patch('goal.journal.time.time_ns', return_value=999_000_000):
            with self.assertRaises(ValueError):
                book.reserve(FIRST, 'before', 10, 2)
        with patch('goal.journal.time.time_ns', return_value=1_000_000_000):
            self.assertEqual(book.reserve(FIRST, 'ok', 10, 2), 3600)
        self.assertEqual(book.status()['remaining'], 400)
        restored = journal.Journal(folder, m)
        with patch('goal.journal.time.time_ns', return_value=1_200_000_000):
            with self.assertRaises(ValueError):
                restored.reconcile('ok', **dict(USAGE, charged=1004))
            event = restored.reconcile('ok', **dict(USAGE, charged=502))
        self.assertEqual(restored.status()['remaining'], 3498)
        self.assertEqual(event, dict(USAGE, charged=502, reserved=3600, settled=True, id='ok',
                                     max_input=10, max_output=2, reserved_ms=1000, settled_ms=1200))
        self.assertEqual(v.account([event], m['policy'], dict(units=0,requests=set())), 502)
        self.assertEqual(v.meter_digest([dict(event, edits=1)]), v.object_digest(book.events(FIRST)))
        with patch('goal.journal.time.time_ns', return_value=1_100_000_000):
            with self.assertRaises(ValueError):
                restored.reserve(FIRST, 'rollback', 2, 1)
        with patch('goal.journal.time.time_ns', return_value=2_000_000_000):
            with self.assertRaises(ValueError):
                restored.reserve(FIRST, 'late', 2, 1)

    def test_window_closes_while_reservation_is_written(self):
        _, _, book = self.windowed()
        with patch('goal.journal.time.time_ns', side_effect=[1_999_000_000, 2_000_000_000]):
            with self.assertRaisesRegex(ValueError, 'service window'):
                book.reserve(FIRST, 'at-limit', 10, 2)
        self.assertEqual(book.status()['pending'], 'at-limit')

    def test_unknown_window_keeps_the_high_hold(self):
        folder, m, book = self.windowed()
        with patch('goal.journal.time.time_ns', return_value=1_999_000_000):
            book.reserve(FIRST, 'last', 10, 2)
        for clock in [2_000_000_000, 1_998_000_000]:
            with patch('goal.journal.time.time_ns', return_value=clock):
                with self.assertRaises(ValueError):
                    book.reconcile('last', **dict(USAGE, charged=502))
        self.assertEqual(journal.Journal(folder, m).status(), dict(
            charged=0, reserved=3600, pending='last', remaining=400))

    def test_pending_survives_restart_and_usage_reconciles(self):
        self.assertEqual(self.book.reserve(FIRST, 'req', 3, 2), 12)
        other = journal.Journal(self.folder, self.manifest)
        self.assertEqual(other.status(), dict(charged=0, reserved=12, pending='req', remaining=10))
        for change in [dict(input=3), dict(hit=-1), dict(output=True), dict(charged=0),
                       dict(model='other'), dict(output=3, charged=12)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                other.reconcile('req', **dict(USAGE, **change))
        with self.assertRaises(ValueError):
            other.reserve(FIRST, 'next', 3, 2)
        with self.assertRaises(ValueError):
            other.finish(FIRST, 'a'*64)
        event = other.reconcile('req', **USAGE)
        self.assertEqual(event, dict(USAGE, id='req', reserved=12, settled=True))
        self.assertEqual(v.account([event], self.manifest['policy'], dict(units=0, requests=set())), 6)
        self.assertEqual(self.book.status()['remaining'], 16)
        with self.assertRaises(ValueError):
            self.book.reconcile('req', **USAGE)
        with self.assertRaises(ValueError):
            self.book.reserve(FIRST, 'req', 3, 2)
        self.assertEqual(self.book.events(FIRST), [event])

    def test_reviewed_history_must_match_every_closed_attempt(self):
        book = self.book
        self.assertEqual(book.closed_history(), [])
        book.reserve(FIRST, 'req', 3, 2)
        with self.assertRaises(ValueError):
            book.closed_history()
        event = book.reconcile('req', **USAGE)
        with self.assertRaises(ValueError):
            book.closed_history()
        book.finish(FIRST, 'a'*64)
        expected = [(FIRST, 1, 'a'*64, False, v.meter_digest([event]))]
        self.assertEqual(journal.Journal(self.folder, self.manifest).closed_history(), expected)
        with book.transaction() as db:
            db.execute("UPDATE requests SET charged=0")
        with self.assertRaises(ValueError):
            book.closed_history()

    def test_reviewed_close_requires_exact_settlements_and_prior_history(self):
        book = self.book
        book.reserve(FIRST, "req", 3, 2)
        event = book.reconcile("req", **USAGE)
        good = (FIRST, 1, "a"*64, False, v.meter_digest([event]))
        for bad in [(SECOND, *good[1:]), (*good[:4], "f"*64), (FIRST, 2, *good[2:])]:
            with self.assertRaises(ValueError):
                book.close_reviewed([bad])
        with self.assertRaises(ValueError):
            book.close_reviewed([good, good])
        book.close_reviewed([good])
        self.assertEqual(book.closed_history(), [good])
        with self.assertRaises(ValueError):
            book.close_reviewed([good])
        book.reserve(SECOND, "req2", 3, 2)
        next_event = book.reconcile("req2", **USAGE)
        next_row = (SECOND, 1, "b"*64, False, v.meter_digest([next_event]))
        with self.assertRaises(ValueError):
            book.close_reviewed([next_row])
        book.close_reviewed([good, next_row])
        self.assertEqual(book.closed_history(), [good, next_row])

    def test_total_trial_request_and_order(self):
        for position in ('unknown', SECOND):
            with self.assertRaises(ValueError):
                self.book.reserve(position, 'x', 2, 1)
        self.book.reserve(FIRST, '1', 3, 2)
        self.book.reconcile('1', **USAGE)
        with self.assertRaises(ValueError):
            self.book.reserve(FIRST, '2', 3, 3)
        self.book.reserve(FIRST, '2', 3, 2)
        self.book.reconcile('2', **USAGE)
        with self.assertRaises(ValueError):
            self.book.reserve(FIRST, '3', 2, 1)
        self.book.finish(FIRST, 'a'*64)
        with self.assertRaises(ValueError):
            self.book.reserve(SECOND, '4', 3, 2)
        with self.assertRaises(ValueError):
            self.book.reserve(FIRST, '5', 2, 1)
        self.book.reserve(SECOND, '6', 2, 1)

    def test_control_debits_shared_budget(self):
        self.book.reserve('R34/A/linux/feedback', 'c', 3, 2)
        self.book.reconcile('c', **USAGE)
        self.book.finish('R34/A/linux/feedback', 'b'*64)
        with self.assertRaises(ValueError):
            self.book.reserve(FIRST, 'x', 3, 4)

    def test_no_reset_no_plan_switch(self):
        with self.assertRaises(FileExistsError):
            journal.create(self.folder, self.manifest)
        other = copy.deepcopy(self.manifest)
        other['policy']['total_units'] += 1
        other['plan_sha256'] = v.plan_digest(other)
        with self.assertRaises(ValueError):
            journal.Journal(self.folder, other).reserve(FIRST, 'req', 3, 2)
        with self.assertRaises(ValueError):
            journal.Journal(self.folder, dict(self.manifest, policy=None))

    def test_external_invalid_requires_preapproved_replacement(self):
        self.book.reserve(FIRST, '1', 2, 1)
        self.book.reconcile('1', **USAGE)
        self.book.finish(FIRST, 'a'*64, invalid=True)
        with self.assertRaises(ValueError):
            self.book.reserve(FIRST, '2', 2, 1, trial=2)
        self.manifest['amendments'].append(dict(position=FIRST, authorization_sha256='c'*64,
                                                 plan_sha256=self.manifest['plan_sha256'],
                                                 original_sha256='a'*64))
        revised = journal.Journal(self.folder, self.manifest)
        revised.reserve(FIRST, '2', 2, 1, trial=2)

    def test_deadline_does_not_restart_and_time_cannot_go_backwards(self):
        with patch('goal.journal.time.time_ns', return_value=100_000_000_000):
            self.book.reserve(FIRST, '1', 2, 1)
        self.book.reconcile('1', **USAGE)
        for now in (99, 160):
            with patch('goal.journal.time.time_ns', return_value=now*1_000_000_000):
                with self.assertRaisesRegex(ValueError, 'deadline'):
                    journal.Journal(self.folder, self.manifest).reserve(FIRST, '2', 2, 1)

    def test_no_implicit_create_or_unsafe_permissions(self):
        path = self.folder / 'other'
        path.mkdir(mode=0o700)
        with self.assertRaises(FileNotFoundError):
            journal.Journal(path, self.manifest).status()
        path.chmod(0o755)
        with self.assertRaises(ValueError):
            journal.create(path, self.manifest)

    def test_mutating_policy_cannot_raise_budget(self):
        self.book.policy['total_units'] = 500
        with self.assertRaises(ValueError):
            self.book.reserve(FIRST, 'changed', 2, 1)

    def test_process_exclusion(self):
        ctx = multiprocessing.get_context('spawn')
        results = ctx.Queue()
        workers = [ctx.Process(target=race, args=(self.folder, self.manifest, str(n), results))
                   for n in range(2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(10)
            self.assertEqual(worker.exitcode, 0)
        self.assertEqual(sorted(results.get(timeout=2) for _ in workers), [False, True])


if __name__ == '__main__':
    unittest.main()
