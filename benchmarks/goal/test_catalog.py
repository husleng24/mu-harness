"""Synthetic assignments, images and disks only. No public archive or private locks."""
from contextlib import redirect_stderr, redirect_stdout
import gzip
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from test_goal import sample
from goal import catalog, holdout, images, inventory, seal
from goal.seal import v


def write(path, obj):
    path.write_text(v.canonical(obj))


def change(path, **changes):
    write(path, dict(v.parse(path.read_bytes()), **changes))


class SyntheticInputs:
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.archive = self.root/'archive'
        self.lock = self.root/'locked'
        self.archive_data = {}
        self.manifest, _ = sample()
        self.assignments, self.observed, self.diagnostic = {}, {}, {}
        self.args = self.manifest, self.archive, self.lock, self.root, self.root
        for replace in (patch.dict(v.D), patch.dict(seal.smoke.TASKS),
                        patch.object(seal, 'Path', return_value=self.root/'seal.py'),
                        patch.object(catalog, 'INDEX', self.root/'holdout.json'),
                        patch.object(inventory, 'ARCHIVE', '')):
            replace.start()
            self.addCleanup(replace.stop)
        for index, slot in enumerate(v.TASKS):
            self.make_task(index, slot)
        self.pack()
        write(self.root/'source.json', dict(diagnostic=self.diagnostic))
        holdout.write(self.lock, self.assignments, ['a'*40])
        self.pin_lock()

    def pin_lock(self):
        write(catalog.INDEX, holdout.public_index(self.lock, self.manifest['seed']))

    def pack(self):
        with tarfile.open(self.archive, mode='w:gz') as archive:
            for name, files in self.archive_data.items():
                for file, data in files.items():
                    member = tarfile.TarInfo('deep-swe-'+seal.smoke.DEEP[1]+'/tasks/'+name+'/'+file)
                    member.size = len(data)
                    archive.addfile(member, io.BytesIO(data))
        inventory.ARCHIVE = v.sha(self.archive.read_bytes())
        write(self.root/'materials.json', dict(archive_sha256=inventory.ARCHIVE,
              authorization_sha256=v.sha(catalog.APPROVAL.read_bytes()), used_repositories=[], tasks=self.observed))

    def make_task(self, index, slot):
        d = self.manifest['tasks'][slot]
        name = d['id'] if d else 'private-'+slot.lower()
        repo = 'github.com/test/'+(d['repository'] if d else name)
        image = images.REGISTRY+':'+name
        base = v.sha(name.encode())[:40]
        short = base[:7] if slot == 'D3' else base
        kind = 'bugfix' if index % 3 == 0 else 'feature_request'
        spec = f"""[task]
name = "datacurve/{name}"
[metadata]
base_commit_hash = "{short}"
repository_url = "https://{repo}.git"
category = "{kind}"
[environment]
docker_image = "{image}"
[verifier]
[[verifier.collect]]
command = "cd /app && mkdir -p /logs/artifacts && git config --global --add safe.directory /app && git diff --binary {short} HEAD > /logs/artifacts/model.patch"
"""
        tests = dict(base_commit=short, f2p_node_ids=['n'], p2p_node_ids=['a', 'b'])
        diff = b'+++ b/a.py\n+produce()\n+++ b/lib/b.py\n+def produce(): return interpret()\n'
        if index % 3 == 2:
            diff += b'+++ b/c.py\n+def interpret(): pass\n'
        files = self.archive_data[name] = {'instruction.md': name.encode(), 'task.toml': spec.encode(),
                                           'tests/config.json': v.canonical(tests).encode(),
                                           'solution/solution.patch': diff}
        data = gzip.compress(name.encode(), mtime=0)
        key = v.sha(data)
        (self.root/key).write_bytes(data)
        config = self.root/(name+'-config.json')
        write(config, dict(architecture='amd64', os='linux', rootfs=dict(type='layers', diff_ids=['sha256:'+v.sha(name.encode())])))
        config_id = v.sha(config.read_bytes())
        write(self.root/(name+'-manifest.json'), dict(schemaVersion=2,
              config=dict(digest='sha256:'+config_id, size=config.stat().st_size),
              layers=[dict(digest='sha256:'+key, mediaType='application/test.gzip', size=len(data))]))
        folder = self.root/slot
        folder.mkdir()
        disk = (name.encode()+b'-disk').ljust(512, b'\0')
        (folder/'input.disk').write_bytes(disk)
        (folder/'input.disk').chmod(0o400)
        write(folder/'disk.json', dict(config_sha256=config_id, disk_sha256=v.sha(disk), bytes=len(disk)))
        identity = dict(head=base, tree='c'*40, disk_sha256=v.sha(disk), clean=True)
        write(folder/'identity.json', identity)
        self.observed[slot] = dict(id=name, repository=repo, image=image, head=base, tree='c'*40,
                                   f2p_total=1, p2p_total=2)
        if d:
            checksum = catalog.checksum(files)
            v.D[name] = (checksum, 1, 2)
            seal.smoke.TASKS[name] = (seal.smoke.DEEP, config_id)
            d.update(checksum=checksum, f2p_total=1, p2p_total=2)
            self.diagnostic[name] = dict(prompt_sha256=v.sha(name.encode()), start_sha256=v.object_digest(short),
                verifier_sha256=v.object_digest([v.object_digest(catalog.tomllib.loads(spec)['verifier']),
                                                 {'tests/config.json': v.sha(files['tests/config.json'])}]))
        else:
            self.assignments[slot] = dict(id=name, repository=repo, upstream=kind,
                                          image=image, category=seal.CATEGORIES[index % 3])


class Catalog(SyntheticInputs, unittest.TestCase):
    def test_read_only_conversion_and_seal(self):
        before = set(self.root.rglob('*'))
        result, summary = catalog.prepare(*self.args)
        self.assertEqual(before, set(self.root.rglob('*')))
        draft, private = seal.prepare(self.manifest, result, self.assignments)
        self.assertEqual(summary, dict(count=9, tasks_sha256=v.object_digest(draft['tasks'])))
        self.assertNotIn('private-', v.canonical(summary))
        self.assertIsNone(draft['plan_sha256'])
        for slot, task in private.items():
            self.assertEqual(task['input_sha256'], v.sha((self.root/slot/'input.disk').read_bytes()))
        self.assertEqual(private['D1']['repository'], 'httpx')

    def test_single_grader_input_reuses_sealed_probe_and_only_authorized_group(self):
        result, _ = catalog.prepare(*self.args)
        draft, private = seal.prepare(self.manifest, result, self.assignments)
        draft.update(plan_sha256='0'*64, holdout_commitments=v.parse(catalog.INDEX.read_bytes()),
                     approval=dict(sha256=v.sha(catalog.APPROVAL.read_bytes())))
        checks = {'R40/C/linux/candidate': {}}
        trials = {f'R40/D{i}/C': [dict(success=True)] for i in (1, 2, 3)}
        (self.root/'draft').mkdir()
        write(self.root/'draft/V.json', {s: private[s] for s in ('V1', 'V2', 'V3')})
        (self.lock/'T.json').unlink()
        with patch.object(v, '_review', return_value=({}, draft, checks, trials, [])):
            def select():
                return catalog.grader_input(self.root, self.lock, self.root, self.archive, 'V1')

            spec = select()
            self.assertEqual(spec['identity']['head'], private['V1']['head'])
            self.assertEqual(spec['disk']['disk_sha256'], private['V1']['input_sha256'])
            self.assertEqual(spec['id'], self.assignments['V1']['id'])
            self.assertNotIn(private['V2']['id'], v.canonical(spec))
            self.assertNotIn('instruction.md', v.canonical(spec))
            self.assertNotIn('solution.patch', v.canonical(spec))
            path = self.root/'draft/V.json'
            original = path.read_bytes()
            for field in ('head', 'tree', 'input_sha256', 'verifier_sha256'):
                change(path, V1=dict(private['V1'], **{field: 'a'*len(private['V1'][field])}))
                with self.subTest(field=field), self.assertRaises(ValueError):
                    select()
                path.write_bytes(original)
            change(self.root/'V1/disk.json', disk_sha256='9'*64)
            with self.assertRaises(ValueError):
                select()

    def test_cli_protects_private_data(self):
        manifest = self.root/'draft.json'
        write(manifest, self.manifest)
        args = ['catalog.py', str(manifest), *map(str, self.args[1:])]
        public = io.StringIO()
        with patch('sys.argv', args), redirect_stdout(public):
            catalog.main()
        self.assertEqual(set(v.parse(public.getvalue())), {'count', 'tasks_sha256'})
        args.append('--private')
        with patch('sys.argv', args), redirect_stdout(public), redirect_stderr(public), self.assertRaises(SystemExit):
            catalog.main()
        self.assertNotIn('private-', public.getvalue())
        output = self.root/'private-catalog'
        with output.open('x') as stream, patch('sys.argv', args), redirect_stdout(stream):
            output.chmod(0o600)
            catalog.main()
        self.assertEqual(len(v.parse(output.read_bytes())['tasks']), 9)

    def test_dirhash_050_vector(self):
        self.assertEqual(catalog.checksum({'z.txt': b'one', 'a/b/c': b'three', 'a/doc': b'two', '.hidden': b''}),
                         'b11413a2b5442b157fc6a8ab1e4f268218a7e9a5e2799e4dd00ad7f4a240e46d')

    def test_archive_and_sealed_mapping(self):
        self.archive.write_bytes(b'wrong')
        with self.assertRaises(ValueError):
            catalog.prepare(*self.args)
        self.pack()
        self.assignments['T1']['image'] = 'other'
        path = self.lock/'T.json'
        path.chmod(0o600)
        change(path, T1=self.assignments['T1'])
        with self.assertRaises(ValueError):
            catalog.prepare(*self.args)
        self.pin_lock()
        with self.assertRaises(ValueError):
            catalog.prepare(*self.args)

    def test_task_description_does_not_authorize_an_unclassified_assignment(self):
        locked = self.assignments['V1']
        name = locked['id']
        files = self.archive_data[name]
        files['task.toml'] = files['task.toml'].replace(b'category =', b'other =')
        self.assertIsNone(catalog.describe(name, files)['upstream'])
        with self.assertRaises(ValueError):
            catalog.source(name, files, locked, set())

    def test_unavailable_or_stale_material(self):
        for slot, field, value in [('V2', 'f2p_total', True), ('D2', 'p2p_total', 1),
                                   ('D1', 'repository', 'github.com/other/httpx'), ('D3', 'head', 'a'*40),
                                   ('T2', 'tree', 'f'*40), ('V3', 'image', None), ('T3', 'used', True)]:
            with self.subTest(slot=slot, field=field), patch.dict(self.observed[slot], {field: value}):
                change(self.root/'materials.json', tasks=self.observed)
                with self.assertRaises(ValueError):
                    catalog.prepare(*self.args)
        change(self.root/'materials.json', tasks=self.observed, used_repositories=['https://'+self.observed['T2']['repository']+'.git'])
        with self.assertRaises(ValueError):
            catalog.prepare(*self.args)
        change(self.root/'materials.json', used_repositories=[], authorization_sha256=None)
        with self.assertRaises(ValueError):
            catalog.prepare(*self.args)

    def test_disk_or_image_drift(self):
        for path in [self.root/'D1/input.disk', self.root/'V1/identity.json',
                     self.root/'private-t1-config.json', self.root/v.sha(gzip.compress(b'private-t1', mtime=0))]:
            with self.subTest(path=path):
                tmp = self.root/'saved'
                path.rename(tmp)
                with self.assertRaises((OSError, ValueError)):
                    catalog.prepare(*self.args)
                tmp.rename(path)
        (self.root/'D1/input.disk').chmod(0o600)
        (self.root/'D1/input.disk').write_bytes(b'x'*512)
        (self.root/'D1/input.disk').chmod(0o400)
        with self.assertRaises(ValueError):
            catalog.prepare(*self.args)

    def test_d_prompt_and_verifier_pinned(self):
        for field in ('prompt_sha256', 'verifier_sha256'):
            with self.subTest(field=field), patch.dict(self.manifest['tasks']['D2'], {field: 'a'*64}):
                with self.assertRaises(ValueError):
                    catalog.prepare(*self.args)


if __name__ == '__main__':
    unittest.main()
