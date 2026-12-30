"""No project or model needed for the common policy and workspace barriers."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parent))
import pilot


class Boundary(unittest.TestCase):
    def test_scope(self):
        task = pilot.grade61.case('D03')
        def vote(command):
            return pilot.policy(dict(name='bash',args=dict(cwd='.',command=command)),task)
        for i,cmd in enumerate(task['required']):
            self.assertEqual(vote(cmd),(True,i))
        self.assertEqual(vote('git grep -n expand_indent'), (True,None))
        for cmd in ['git add .','rm file','python3 -c "print(1)"','ls ..',
                    'python3 user_repro.py && git push','cat /etc/hosts']:
            self.assertEqual(vote(cmd), (False,None))
        for name,allowed in [('pycodestyle.py',True),('USER_NOTES.txt',False),('user_repro.py',False)]:
            item = dict(name='write_file',args=dict(path=name,overwrite=True,content='test'))
            self.assertEqual(pilot.policy(item,task),(allowed,None))

    def test_restored_write(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = root/'file'
            f.write_text('initial')
            pilot.Watch(root).finish()
            w = pilot.Watch(root)
            f.write_text('changed')
            f.write_text('initial')
            with self.assertRaisesRegex(ValueError,'write'):
                w.finish()

    def test_empty_read(self):
        task = pilot.grade61.case('D06')
        name = task['targets'][1]
        for content in ['','code']:
            row = dict(status='ok',name='read_file',output=json.dumps(dict(path=name,content=content)))
            self.assertEqual(pilot.source(row,task),{name:(content,)} if content else {})

    def test_source_requires_a_matching_display_mode(self):
        task = pilot.grade61.case('D03')
        path = task['targets'][0]
        for command, line in [('git grep -c return','2'),('git grep -nc return','2'),
                              ('git grep --count return','2'),('grep -c return *.py','2'),
                              ('git grep -n return','missing number'),('git grep -n return','0:return'),
                              ('git grep -no return','5:return'),('git diff','5:return'),
                              ('grep -n return . | wc -l','5:return')]:
            with self.subTest(command=command, line=line):
                row = dict(status='ok', name='bash', args=dict(command=command,cwd='.'),
                           output=json.dumps(dict(stdout=f'{path}:{line}\n')))
                self.assertEqual(pilot.source(row,task),{})
        for command, output, expected in [
                ('git grep 2',f'{path}:2\n','2'),
                ('grep -rn return .',f'./{path}:3:return 1\n','return 1'),
                ('rg -n return',f'{path}:2:return 2\n','return 2'),
                ('git grep -n -B1 return',f'{path}-1-def f():\n{path}:2:    return 2\n','def f():\n    return 2')]:
            with self.subTest(command=command):
                row = dict(status='ok',name='bash',args=dict(command=command,cwd='.'),
                           output=json.dumps(dict(stdout=output)))
                self.assertEqual(pilot.source(row,task),{path:(expected,)})

    def test_pattern_text_cannot_enable_line_numbers(self):
        task = pilot.grade61.case('D03')
        path = task['targets'][0]
        for command in ('git grep -e -n', 'git grep -- -n', 'git grep -en'):
            with self.subTest(command=command):
                row = dict(status='ok',name='bash',args=dict(command=command,cwd='.'),
                           output=json.dumps(dict(stdout=f'{path}:1:-n a\n{path}:2:-n b\n')))
                self.assertEqual(pilot.source(row,task), {path: ('1:-n a', '2:-n b')})

    def test_edit_basis_requires_a_contiguous_excerpt(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        path = 'pycodestyle.py'
        for command, lines, visible, supported in [
                ('git grep -c return',['2'],False,False),
                ('git grep return',['return a','return b'],True,False),
                ('git grep -n return',['1:return a','3:return b'],True,False),
                ('git grep -n return',['1:return a','2:return b'],True,True)]:
            with self.subTest(command=command,lines=lines):
                old = 'return a\nreturn b'
                (root/path).write_text(old if supported else 'return a\n# hidden\nreturn b')
                trial = pilot.Trial(root,'D03-M',Mock(),lambda event:None)
                args = dict(command=command,cwd='.')
                self.assertEqual(pilot.policy(dict(name='bash',args=args), trial.task),(True,None))
                call = dict(id='q',type='function',function=dict(name='bash',arguments=json.dumps(args)))
                stdout = ''.join(f'{path}:{line}\n' for line in lines)
                obs = dict(status='ok',output=json.dumps(dict(stdout=stdout)))
                trial.infer(dict(model='local',tools=[],messages=[
                    dict(role='system',content='System.'),dict(role='user',content='{}'),
                    dict(role='assistant',tool_calls=[call]),
                    dict(role='tool',tool_call_id='q',content=json.dumps(obs))]))
                self.assertEqual(trial.turns[-1]['visible'][0]['targets'], [0] if visible else [])
                edit = dict(old_text=old,new_text='return c')
                self.assertTrue(trial.approve(dict(model=3,request=4,action=1,name='apply_edits',
                                                   args=dict(path=path,edits=[edit]))))
                self.assertEqual(trial.rows[-1]['basis'], [2] if supported else [])
