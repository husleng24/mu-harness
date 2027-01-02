"""Isolated task inputs and reconstructible delivery on a disposable host repository."""
import base64
import contextlib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'app/runtime'))
import isolated_git
import client
import isolated
from isolated_git import select, verify


class IsolatedGit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.git('init', '-q', '--template=')
        (self.root / 'src').mkdir()
        for name in ['AGENTS.md', '.gitignore', 'src/code', 'src/gone', 'src/removed', 'other']:
            (self.root / name).write_bytes(b'old\n')
        self.git('add', '-f', '.')
        self.git('commit', '-qm', 'base')

    def git(self, *args, data=None):
        env = dict(PATH='/usr/bin:/bin', HOME='/nonexistent',
                   GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null')
        return subprocess.check_output(['/usr/bin/git', '-c', 'user.name=Test',
                                        '-c', 'user.email=test@invalid', *args],
                                       cwd=self.root, env=env, input=data)

    def test_preview_matches_start_and_never_enters_the_backend(self):
        (self.root / 'src/gone').unlink()
        (self.root / 'src/code').write_bytes(b'changed\n')
        (self.root / 'extra').write_bytes(b'\0')
        args = ['--workspace', str(self.root), '--path', 'src', '--add', 'extra', '--', 'inspect']
        with patch.object(client, 'backend', side_effect=client.Stopped('stop before guest')) as backend, \
                patch.object(client, 'notify') as notify, patch.object(client, 'emit') as emit:
            self.assertEqual(isolated.run(client, args, preview=True), 0)
            backend.assert_not_called()
            emit.assert_called_once_with(b'=closed')
            with self.assertRaisesRegex(client.Stopped, 'stop before guest'):
                isolated.run(client, args)
        preview, start = notify.call_args_list
        self.assertEqual(preview.args, ('preview',))
        self.assertEqual(start.args, ('start',))
        self.assertEqual(preview.kwargs, {k: start.kwargs[k] for k in ('files', 'inputs')})
        self.assertEqual(preview.kwargs['inputs']['dirty'], ['src/code'])
        self.assertEqual(preview.kwargs['inputs']['deleted'], ['src/gone'])

    def test_start_and_upload_share_one_read_and_delivery_rechecks_it(self):
        # Save a same-length edit just before the next open of this file.
        opens = 0
        original = os.open

        def save_on_reopen(path, *args, **kwargs):
            nonlocal opens
            if path == 'code':
                opens += 1
                if opens == 2:
                    (self.root / 'src/code').write_bytes(b'new\n')
            return original(path, *args, **kwargs)

        def backend(payload):
            files = payload['spec']['files']
            selection = payload['spec']['input_selection']
            self.assertNotIn('input_selection', audit.call_args.kwargs['inputs'])
            self.assertEqual(files, audit.call_args.kwargs['files'])
            self.assertEqual(selection, dict(tracked_directories=[], tracked_files=['AGENTS.md', 'src/code'],
                                             added_files=[]))
            data = {name: base64.b64decode(raw) for (name, _), raw in zip(files, payload['contents'])}
            self.assertEqual(data['src/code'], b'old\n')
            self.assertEqual(opens, 1)
            return contextlib.nullcontext((None, None))

        args = ['--workspace', str(self.root), '--path', 'src/code', '--offline', '--', 'inspect']
        with patch.object(os, 'open', save_on_reopen), patch.object(client, 'backend', backend), \
                patch.object(client, 'execute', return_value=(None, {}, 'unverified')), \
                patch.object(client, 'notify') as audit, patch.object(client, 'emit'), \
                self.assertRaisesRegex(client.Stopped, 'source or destination drift'):
            isolated.run(client, args)
        self.assertEqual(audit.call_args.args, ('start',))
        self.assertEqual(audit.call_args.kwargs['inputs']['dirty'], [])
        self.assertEqual(opens, 2)

    def test_select_worktree_with_local_changes(self):
        (self.root / 'src/gone').unlink()
        self.git('rm', '-q', 'src/removed')
        (self.root / 'src/code').write_bytes(b'staged\n')
        self.git('add', 'src/code')
        (self.root / 'src/code').write_bytes(b'worktree\n')
        (self.root / 'include').write_bytes(b'new')
        (self.root / 'src/skip').write_bytes(b'secret')
        files, info, _, _ = select(client, self.root, ['src'], ['include'])
        self.assertEqual(files, [['AGENTS.md', True], ['include', True], ['src/code', True]])
        self.assertEqual(info['added'], ['include'])
        self.assertEqual(info['dirty'], ['src/code'])
        self.assertEqual(info['deleted'], ['src/gone', 'src/removed'])
        self.assertEqual(info['bytes'], len(b'old\nnewworktree\n'))
        files, info, _, _ = select(client, self.root, [], [])
        self.assertEqual(info['excluded'], ['.gitignore'])
        self.assertEqual([name for name, _ in files], ['AGENTS.md', 'other', 'src/code'])
        self.assertEqual(info['input_selection'], dict(tracked_directories=['.'], tracked_files=[], added_files=[]))

    def test_identical_snapshots_retain_their_directory_and_file_selections(self):
        (self.root / 'src/nested').mkdir()
        (self.root / 'src2').mkdir()
        for name in ['src/nested/input', 'src2/code', 'src2/other']:
            (self.root / name).touch()
        self.git('add', 'src', 'src2')
        (self.root / 'src/local').touch()
        (self.root / 'src2/local').touch()
        additions = ['src2/local', 'src/local']
        left = ['src2/other', 'src/nested', 'src/', 'src/code', 'src', 'src2/code']
        right = ['src2', 'src/removed', 'src/code', 'src/gone', 'src/nested/input']
        files, info, _, contents = select(client, self.root, left, additions)
        other_files, other_info, _, other_contents = select(client, self.root, right, additions)
        self.assertEqual((files, contents), (other_files, other_contents))
        self.assertEqual(info['input_selection'], dict(
            tracked_directories=['src'], tracked_files=['AGENTS.md', 'src2/code', 'src2/other'],
            added_files=['src/local', 'src2/local']))
        self.assertEqual(other_info['input_selection'], dict(
            tracked_directories=['src2'],
            tracked_files=['AGENTS.md', 'src/code', 'src/gone', 'src/nested/input', 'src/removed'],
            added_files=['src/local', 'src2/local']))
        _, both, _, _ = select(client, self.root, right + left, additions)
        self.assertEqual(both['input_selection'], dict(
            tracked_directories=['src', 'src2'], tracked_files=['AGENTS.md'],
            added_files=['src/local', 'src2/local']))

    def test_selection_omits_scopes_with_no_captured_tracked_files(self):
        (self.root / 'hidden').mkdir()
        (self.root / 'hidden/.private').touch()
        self.git('add', '-f', 'hidden/.private')
        self.git('rm', '-qr', 'src', 'other', 'AGENTS.md')
        (self.root / 'hidden/local').touch()
        for paths in [[], ['.'], ['src', 'other', 'hidden']]:
            with self.subTest(paths=paths):
                files, info, _, _ = select(client, self.root, paths, ['hidden/local'])
                self.assertEqual(files, [['hidden/local', True]])
                self.assertEqual(info['input_selection'], dict(
                    tracked_directories=[], tracked_files=[], added_files=['hidden/local']))

    def test_selection_never_invokes_project_filters_and_marks_dependencies(self):
        self.git('config', 'filter.local.clean', 'touch invoked; cat')
        (self.root / '.gitattributes').write_bytes(b'other filter=local\n')
        (self.root / 'other').write_bytes(b'changed')
        (self.root / 'binary').write_bytes(b'\0')
        (self.root / 'large').write_bytes(b'a' * 262145)
        (self.root / 'src/code').chmod(0o755)
        files, info, versions, contents = select(client, self.root, ['.'], ['large', 'binary'])
        self.assertEqual(info['input_selection'], dict(
            tracked_directories=['.'], tracked_files=[], added_files=['binary', 'large']))
        spec = dict(build=True, files=files, changes=[])
        self.assertEqual((versions, contents), client.snapshot(self.root, spec, None))
        self.assertEqual(info['executables'], ['src/code'])
        self.assertEqual(info['dependencies'], ['binary', 'large'])
        self.assertFalse(dict(files)['binary'])
        self.assertFalse(dict(files)['large'])
        self.assertEqual(info['dirty'], ['other', 'src/code'])
        self.assertFalse((self.root / 'invoked').exists())
        (self.root / 'large').write_bytes(b'a' * 1048577)
        with self.assertRaisesRegex(ValueError, '1 MiB'):
            select(client, self.root, [], ['large'])

    def test_start_rejects_occupied_output_and_case_aliases(self):
        with self.assertRaisesRegex(client.Stopped, 'delivery target exists'):
            select(client, self.root, [], [], self.root / 'other')
        (self.root / 'OTHER').touch()
        with self.assertRaises(ValueError):
            select(client, self.root, [], ['OTHER'])

    def test_no_path_expansion_or_link_traversal(self):
        for path in ['../src', '/src', 'other*', '.git', 'src/unknown']:
            with self.subTest(path=path), self.assertRaises(ValueError):
                select(client, self.root, [path], [])
        (self.root / 'linked').symlink_to(self.root / 'src')
        for name in ['linked', 'linked/code', 'missing', 'src/code']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                select(client, self.root, [], [name])
        os.link(self.root / 'src/code', self.root / 'duplicate')
        with self.assertRaises(ValueError):
            select(client, self.root, [], [])

    def test_too_many_files_requires_a_smaller_selection(self):
        entry = b'100644 ' + self.git('rev-parse', 'HEAD:other').strip()
        entries = b''.join(entry + b'\tbulk/%d\0' % n for n in range(1024))
        self.git('update-index', '-z', '--index-info', data=entries)
        (self.root / 'bulk').mkdir()
        for n in range(1024):
            (self.root / 'bulk' / str(n)).touch()
        with self.assertRaisesRegex(ValueError, '1024'):
            select(client, self.root, [], [])
        files, _, _, _ = select(client, self.root, ['src/code'], [])
        self.assertEqual(files, [['AGENTS.md', True], ['src/code', True]])

    def test_deleted_paths_do_not_use_candidate_slots(self):
        entry = b'100644 ' + self.git('rev-parse', 'HEAD:other').strip()
        entries = b''.join(entry + b'\tbulk/%d\0' % n for n in range(1024))
        self.git('update-index', '-z', '--index-info', data=entries)
        files, info, _, _ = select(client, self.root, [], [])
        self.assertEqual(len(info['deleted']), 1024)
        self.assertEqual(len(files), 5)

    @staticmethod
    def digest_of(tree):
        hashes = {n: hashlib.sha256(b).hexdigest() for n, b in tree.items()}
        return hashlib.sha256(json.dumps(hashes, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

    def test_patch_rebuild_matches_the_frozen_tree_and_preserves_the_checkout(self):
        spec = dict(files=[['src/code', True], ['src/gone', True], ['dep', False]])
        contents = [base64.b64encode(b).decode() for b in (b'old\n', b'old\n', b'\0')]
        patch = b"""diff --git a/src/code b/src/code
--- a/src/code
+++ b/src/code
@@ -1,1 +1,1 @@
-old
+new
diff --git a/src/gone b/src/gone
deleted file mode 100644
--- a/src/gone
+++ /dev/null
@@ -1,1 +0,0 @@
-old
diff --git a/path/new b/path/new
new file mode 100644
--- /dev/null
+++ b/path/new
@@ -0,0 +1,1 @@
+more
"""
        ops = [['src/code', 'src/code'], ['src/gone', None], [None, 'path/new']]
        tree = {'src/code': b'new\n', 'path/new': b'more\n', 'dep': b'\0'}
        digest = self.digest_of(tree)
        verify(self.root, spec, contents, patch, ops, digest)
        self.assertEqual((self.root / 'src/code').read_bytes(), b'old\n')
        self.assertEqual((self.root / 'src/gone').read_bytes(), b'old\n')
        self.assertFalse((self.root / 'path').exists())
        with self.assertRaises(ValueError):
            verify(self.root, spec, contents, patch, ops, '0' * 64)
        with self.assertRaises(ValueError):
            verify(self.root, spec, contents, patch, ops[1:], digest)
        with self.assertRaises(ValueError):
            verify(self.root, spec, contents, patch.replace(b'-old', b'-bad'), ops, digest)
        (self.root / 'path').mkdir()
        (self.root / 'path/NEW').write_bytes(b'untracked')
        with self.assertRaises(ValueError):
            verify(self.root, spec, contents, patch, ops, digest)
        self.assertEqual((self.root / 'path/NEW').read_bytes(), b'untracked')

    def test_previous_revision_rebuilds_only_in_private_copies(self):
        (self.root / 'dep').write_bytes(b'\0')
        self.git('config', 'diff.local.command', 'touch invoked')
        (self.root / '.gitattributes').write_text('src/code diff=local\n')
        files, _, _, contents = select(client, self.root, ['src/code', 'src/gone'], ['dep'])
        spec = dict(files=files)
        delta = {'src/code': 'bmV3', 'src/gone': None, 'new/path': 'b2xkCg==', 'empty': ''}
        tree = {'AGENTS.md': b'old\n', 'src/code': b'new', 'new/path': b'old\n', 'dep': b'\0', 'empty': b''}
        digest = self.digest_of(tree)
        raw = isolated_git.previous_patch(self.root, spec, contents, delta, digest)
        self.git('apply', '--check', '-', data=raw)
        self.assertNotIn(b'rename', raw)
        self.assertEqual((self.root / 'src/code').read_bytes(), b'old\n')
        self.assertTrue((self.root / 'src/gone').is_file())
        for name in ('new', 'empty', 'invoked'):
            self.assertFalse((self.root / name).exists())
        with self.assertRaisesRegex(ValueError, 'tree'):
            isolated_git.previous_patch(self.root, spec, contents, delta, '0' * 64)
        (self.root / 'EMPTY').touch()
        with self.assertRaises(ValueError):
            isolated_git.previous_patch(self.root, spec, contents, delta, digest)

    def test_previous_revision_rejects_invalid_changes_before_diff(self):
        spec = dict(files=[['src/code', True], ['dep', False]])
        contents = ['b2xkCg==', 'AA==']
        encoded = base64.b64encode(b'x' * (256 << 10)).decode()
        for delta in [None, {}, ['bad'], {'../x': ''}, {'/x': ''}, {'.git/config': ''},
                      {'src/code': 1}, {'new': None}, {'dep': None}, {'dep': 'YQ=='},
                      {'new': 'AA=='}, {'new': '/w=='}, {'new': '*'}, {'new': 'YR=='},
                      {'src/code': encoded, 'new': 'YQ=='}, {'SRC/another': ''},
                      {'new/x': '', 'new': ''}, {'src/code': None, 'src/code/new': ''}]:
            with self.subTest(keys=list(delta) if delta else delta), \
                    patch('subprocess.Popen') as git, self.assertRaises(ValueError):
                isolated_git.previous_patch(self.root, spec, contents, delta, '0' * 64)
            git.assert_not_called()

    def test_prior_bytes_require_a_controller_that_can_withhold_them(self):
        args = ['--workspace', str(self.root), '--path', 'src', '--offline', '--', 'inspect']
        for module, attr in ((client, 'SUPPORTS_PREVIOUS'), (isolated_git, 'previous_patch')):
            with self.subTest(part=attr), patch.object(module, attr, None, create=True), \
                    patch.object(client, 'notify'), \
                    patch.object(client, 'backend', side_effect=client.Stopped('before guest')) as backend, \
                    self.assertRaisesRegex(client.Stopped, 'before guest'):
                isolated.run(client, args)
            self.assertFalse(backend.call_args.args[0]['spec'].get('previous_evidence'))

    def test_previous_revision_is_not_shown_after_source_drift_or_guest_failure(self):
        historical = isolated.PriorRevision(dict(version='a'*64), dict(delta={'src/code': 'bmV3'}))
        args = ['--workspace', str(self.root), '--path', 'src', '--offline', '--', 'inspect']

        @contextlib.contextmanager
        def backend(_):
            yield None, None
            if fail:
                raise client.Stopped('guest exit')
            (self.root / 'src/code').write_bytes(b'new\n')

        for fail in (True, False):
            with self.subTest(fail=fail), patch.object(client, 'backend', backend), \
                    patch.object(client, 'execute', return_value=historical), \
                    patch.object(client, 'notify'), patch.object(historical, 'display') as display, \
                    self.assertRaisesRegex(client.Stopped, 'guest exit' if fail else 'drift'):
                isolated.run(client, args)
            display.assert_not_called()

    def test_previous_revision_spends_only_one_reconstruction_interval(self):
        spec = dict(files=[['src/code', True]])
        with patch.object(isolated_git, '_git_output', return_value=(1, b'patch')) as diff, \
                patch('time.monotonic', side_effect=[0, isolated_git.RECONSTRUCT_SECONDS]), \
                patch('subprocess.run') as apply, self.assertRaisesRegex(ValueError, 'timed out'):
            isolated_git.previous_patch(self.root, spec, ['b2xkCg=='], {'src/code': 'bmV3'}, '0'*64)
        self.assertEqual(diff.call_args.kwargs['deadline'], isolated_git.RECONSTRUCT_SECONDS)
        apply.assert_not_called()

    def test_previous_revision_limits_rendered_patch_even_for_a_small_delta(self):
        spec = dict(files=[['src/code', True]])
        contents = [base64.b64encode(b'x' * (256 << 10)).decode()]
        with self.assertRaisesRegex(ValueError, 'patch'):
            isolated_git.previous_patch(self.root, spec, contents, {'src/code': None}, self.digest_of({}))


if __name__ == '__main__':
    unittest.main()
