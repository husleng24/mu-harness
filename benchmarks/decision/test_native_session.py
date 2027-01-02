"""Real approved edits across forced Flash context replacement, without a model."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from chat_budget import chat_line, history
from repository import propose
from terminal import interact


class NativeSession(unittest.TestCase):
    def exercise(self, stored):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            work = root/'work'
            work.mkdir()
            store = root/'journal'
            if stored:
                store.mkdir(mode=0o700)
            observed = []
            for path in ['source', 'test']:
                (work/path).write_text('pending\n')

            def respond(body, turn):
                self.assertEqual(body['model'], 'deepseek-flash')
                messages = body['messages']
                limits = json.loads(messages[1]['content'])['bash_limits']
                self.assertEqual(limits['timeout_ms'], 120000)
                self.assertIn('blocked', limits['on_timeout'])
                projected, raw, native = history(body)
                tools = {t['function']['name'] for t in body['tools']}
                self.assertEqual('read_evidence' in tools, turn >= 17)
                self.assertEqual(bool(projected), turn >= 17)
                if turn < 16:
                    if turn:
                        self.assertEqual(json.loads(native[-1]['output'])['content'], 'pending\n')
                    text = propose('read_file', dict(path=['source','test'][turn%2], offset=0, length=10))
                elif turn == 16:
                    self.assertIn('segment1', str(messages))
                    text = ''.join(propose('apply_edits', dict(path=path, edits=[
                        dict(old_text='pending', new_text='ready')])) for path in ['source', 'test'])
                elif turn == 17:
                    self.assertEqual([m['role'] for m in messages], ['system', 'user', 'user'])
                    self.assertEqual(projected[0]['first_record'], 1)
                    self.assertEqual(len(raw), 18)
                    self.assertNotIn('segment', str(messages))
                    self.assertNotIn('t17c', str(messages))
                    edits = [json.loads(row['output']) for row in raw[-2:] if row['status'] == 'ok']
                    self.assertEqual(len(edits), 2)
                    for report in edits:
                        self.assertTrue(report['applied'])
                        self.assertEqual(report['change']['after_sha256'], sha256(b'ready\n').hexdigest())
                    self.assertEqual([e['change']['path'] for e in edits], ['source', 'test'])
                    text = propose('bash', dict(cwd='.', command='test "$(cat source)" = ready && cmp source test && echo confirmed'))
                else:
                    self.assertEqual(turn, 18)
                    self.assertEqual(native[-1]['status'], 'ok')
                    self.assertIn('confirmed', native[-1]['output'])
                    text = 'checked'
                packet = json.loads(chat_line(text, turn+1))
                if turn == 16:
                    packet['usage'] = dict(prompt_tokens=995890, completion_tokens=14, total_tokens=995904)
                observed.append(turn)
                return dict(completion=packet), None

            cmd = [PEER, 'run', '--provider', 'deepseek', '--model', 'deepseek-flash',
                   '--workspace', work, '--allow-read', '--allow-write', '--allow-exec',
                   '--requests', '19', '--steps', '64', '--memory', 'native', *(['--store', store] if stored else []), '--', 'Repair and check']
            with patch.dict(os.environ, MU_CONFIG_DIR=str(root/'config')):
                result = interact(cmd, respond, lambda review: True, chat=True)
            self.assertEqual(result['exit'], 0, result['diagnostic'])
            self.assertEqual(result['answer'], 'checked')
            self.assertEqual(observed, list(range(19)))
            self.assertIn('generation=1 main_dispatches=19 summary_dispatches=0', result['diagnostic'])
            self.assertEqual([r['name'] for r in result['reviews']], ['apply_edits', 'apply_edits', 'bash'])
            self.assertFalse((root/'config'/'tasks').exists())
            self.assertEqual((store/'memory.sqlite3').exists(), stored)
            self.assertEqual([p.read_bytes() for p in (work/'source', work/'test')], [b'ready\n']*2)

    def test_flash_selection_and_persistence_are_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            work = root/"workspace"
            work.mkdir()
            cmd = [PEER, "run", "--provider", "deepseek", "--model", "deepseek-flash",
                   "--workspace", work, "--allow-read", "--requests", "1"]
            for mode in (None, "decision", "capacity", "native"):
                options = ["--memory", mode] if mode else []
                with self.subTest(mode=mode), patch.dict(os.environ, MU_CONFIG_DIR=str(root/"config")):
                    row = interact(cmd + options + ["--", "Report the model."],
                                   lambda body, turn: (dict(text=body["model"]), None), lambda _: False, chat=True)
                    self.assertEqual((row["exit"], row["answer"]), (0, "deepseek-flash"), row["diagnostic"])
                    self.assertIn("memory=" + (mode or "decision") + " ", row["diagnostic"])
                    self.assertEqual("native_fit=" in row["diagnostic"], mode == "native")
                    self.assertFalse((root/"config").exists())

    def test_payload_not_limited_by_record_slots(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            chunk = 24576
            (work/'large').write_bytes(b'x'*(24*chunk))

            def respond(body, turn):
                projected, raw, native = history(body)
                self.assertNotIn('bash_limits', json.loads(body['messages'][1]['content']))
                self.assertFalse(projected)
                self.assertEqual(len(native), 8*turn)
                for observation in native[-8:]:
                    self.assertEqual(json.loads(observation['output'])['content'], 'x'*chunk)
                text = 'seen' if turn == 3 else ''.join(
                    propose('read_file', dict(path='large', offset=i*chunk, length=chunk))
                    for i in range(8*turn, 8*turn+8))
                return dict(completion=json.loads(chat_line(text, turn+1))), None

            cmd = [PEER, 'run', '--provider', 'deepseek', '--model', 'deepseek-flash',
                   '--workspace', work, '--allow-read', '--memory', 'native', '--steps', '48',
                   '--requests', '4', '--', 'Read all ranges']
            result = interact(cmd, respond, lambda review: False, chat=True)
            self.assertEqual(result['exit'], 0, result['diagnostic'])
            self.assertEqual(result['answer'], 'seen')

    def test_after_edits(self):
        for stored in ([False, True] if STORE else [False]):
            with self.subTest(stored=stored):
                self.exercise(stored)


if __name__ == '__main__':
    PEER = Path(sys.argv.pop(1)).resolve()
    STORE = sys.argv.pop(1) == "1"
    unittest.main()
