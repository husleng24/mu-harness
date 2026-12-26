"""Only synthetic responses, no HTTP or account access."""
import copy
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import judge
import verify as v
import project as p

BINARY=Path(sys.argv[1]).resolve()
LOG=Path(sys.argv[2])
PAYLOAD=json.dumps(dict(model=v.MODEL, reasoning_effort='low',max_tokens=2048,stream=False,tool_choice='auto',
                        messages=[dict(role='system'),dict(role='user',content=json.dumps(dict(task=p.TASK,workspace_rules=None)))],
                        tools=[{'function':{'name':name}} for name in v.NAMES])).encode()


class Controls(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        parent=Path(self.tmp.name).resolve()
        self.root=parent/'candidate'
        self.root.mkdir(mode=0o700)
        self.log=(parent/'test.jsonl').open('x')
        self.addCleanup(self.log.close)
        self.b=v.Meter('',self.log)
        self.rows=[json.loads(line) for line in LOG.read_text().splitlines()]

    def test_no_replay_on_transport_failure(self):
        with patch.object(v,'fake',side_effect=TimeoutError()) as dispatch:
            with self.assertRaises(TimeoutError):
                v.run(self.b,BINARY)
            with self.assertRaises(ValueError):
                self.b.exchange(PAYLOAD)
            self.assertEqual((dispatch.call_count,self.b.attempts,self.b.measured),(1,1,0))
            with self.assertRaises(ChildProcessError):
                os.waitpid(-1,os.WNOHANG)

    def test_unknown_usage(self):
        for reply in ((503,b''),(200,b'{}'),(200,b'{"usage":null}'),(200,b'{"x":0,"x":1}')):
            b=v.Meter('',self.log)
            with patch.object(v,'fake',return_value=reply) as dispatch:
                with self.assertRaises((ValueError,TypeError,KeyError)):
                    b.exchange(PAYLOAD)
                with self.assertRaises(ValueError):
                    b.exchange(PAYLOAD)
                self.assertEqual((dispatch.call_count,b.measured),(1,0))

    def test_bad_counts(self):
        for field,value in [('prompt_cache_miss_tokens',0),('completion_tokens',2049),('total_tokens',True)]:
            data=json.loads(v.fake(json.loads(PAYLOAD))[1]); data['usage'][field]=value
            b=v.Meter('',self.log)
            with patch.object(v,'fake',return_value=(200,json.dumps(data).encode())):
                with self.assertRaises(AssertionError):
                    b.exchange(PAYLOAD)
                self.assertTrue(b.closed and not b.measured)

    def test_stop(self):
        with patch.object(v,'fake') as dispatch:
            for attr,value in [('units',100_000_000),('attempts',8),('started',time.monotonic()-210)]:
                b=v.Meter('',self.log)
                setattr(b,attr,value)
                b.measured=b.attempts
                with self.assertRaises((ValueError,TimeoutError)):
                    b.exchange(PAYLOAD)
            with self.assertRaises(AssertionError):
                self.b.exchange(PAYLOAD.replace(b'2048',b'2049'))
            dispatch.assert_not_called()

    def test_cost_stops_next_dispatch(self):
        # No real key, transport or ledger. One simulated response crosses
        # the stopping threshold. Even a valid next call cannot dispatch.
        data=json.loads(v.fake(json.loads(PAYLOAD))[1])
        meter=v.Meter('not-a-service-credential',self.log)
        meter.units=100_000_000-1
        with patch.object(meter,'record'), patch.object(v,'post',return_value=(200,json.dumps(data).encode())) as send:
            meter.exchange(PAYLOAD)
            self.assertEqual(meter.units,99_999_999+4*3+200*8+800*7)
            with self.assertRaises(ValueError):
                meter.exchange(PAYLOAD)
            self.assertEqual(send.call_count,1)

    def test_interrupted_meter(self):
        previous=signal.signal(signal.SIGALRM,v.deadline)
        try:
            with patch.object(v,'fake',side_effect=lambda _:time.sleep(10)):
                signal.setitimer(signal.ITIMER_REAL,0.15)
                with self.assertRaises(TimeoutError):
                    self.b.exchange(PAYLOAD)
        finally:
            signal.setitimer(signal.ITIMER_REAL,0)
            signal.signal(signal.SIGALRM,previous)
        self.assertTrue(self.b.closed and self.b.attempts==1 and not self.b.measured)
        self.assertEqual([json.loads(x)['kind'] for x in Path(self.log.name).read_text().splitlines()],['attempt'])

    def test_denied_commands(self):
        fake=v.fake
        def unsafe(body):
            if len(body['messages'])>2:
                self.assertEqual(json.loads(body['messages'][-1]['content'])['status'],'denied')
                raise PermissionError()
            rc,raw=fake(body)
            data=json.loads(raw)
            fn=data['choices'][0]['message']['tool_calls'][-1]['function']
            fn['arguments']=json.dumps(dict(cwd='.',command='sh report.sh; printf bad > new'))
            return rc,json.dumps(data).encode()
        with patch.object(v,'fake',side_effect=unsafe):
            with self.assertRaises(PermissionError):
                v.run(self.b,BINARY)
        self.assertEqual([r[-1] for r in self.b.reviews],[False])

    def test_protected_files_and_scripts(self):
        for name,text in p.BASE.items():
            (self.root/name).write_text(text)
        self.assertTrue(p.exact(self.root,p.SOURCE))
        for name in ('report.sh','test.c','search.c','../x'):
            args=dict(path=name,edits=[dict(old_text='<=',new_text='<; /* other */')])
            self.assertIsNone(p.replacement('apply_edits',args,p.SOURCE))
        (self.root/'test.c').write_text('pass')
        self.assertFalse(p.exact(self.root,p.SOURCE))
        with self.assertRaises(AssertionError):
            p.check(self.root,p.SOURCE)
        self.assertGreater(p.independent(p.SOURCE.replace('<=','!='))[1],0)

    def test_wrong_identity_evidence_or_delivery(self):
        sha=os.getenv('GITHUB_SHA')
        for event,field,value in [('review','model',19),('observation','source','different'),('reply','model',4),
                                  ('usage','units',10),('accounting','http',0),('verdict','wrong',1)]:
            rows=copy.deepcopy(self.rows)
            next(r for r in rows if r['kind']==event)[field]=value
            with self.assertRaises(AssertionError):
                judge.audit(rows,False,sha)
        with self.assertRaises(AssertionError):
            judge.audit(self.rows,True,sha)
        path=self.root/'copy.c'; path.write_text(p.SOURCE)
        with self.assertRaises(AssertionError):
            judge.verify(LOG,'offline',sha,path)

    def test_unsupported_isolation(self):
        if sys.platform!='linux':
            self.skipTest('Linux refusal only')
        cli=[str(BINARY),'run','--provider','deepseek','--model',v.MODEL,'--workspace',str(self.root),
             '--allow-read','--allow-exec','--requests','1','--memory','keep','--isolated-output','out','--','hello']
        result=subprocess.run(cli,env=dict(p.CLEAN,HOME=str(self.root),MU_DEEPSEEK_API_KEY='fixture-only'),
                              timeout=10,stdin=subprocess.DEVNULL,capture_output=True)
        self.assertEqual(result.returncode,1)
        self.assertIn(b'backend unavailable',result.stderr)
        self.assertIn(b'model_http_attempts=0',result.stderr)


if __name__=='__main__':
    if not __debug__ or 'BENCH_MODEL_API_KEY' in os.environ:
        raise RuntimeError('no credentials, assertions required')
    unittest.main(argv=[sys.argv[0]],verbosity=2)
