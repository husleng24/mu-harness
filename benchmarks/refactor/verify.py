"""Single-use, credential-separated coding acceptance. Print only allowlisted metrics."""
from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import select
import shlex
import signal
import socket
import sqlite3
import sys
import tempfile
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'tests'), str(Path(__file__).resolve().parent)]
from tui_pty import Terminal
import project as p

MODEL = 'deepseek-flash'
CAP = 8
NAMES = ['read_file','write_file','apply_edits','bash','read_job']
PROMPT = b'\nType yes to authorize this action only; anything else denies: '
REVIEW = re.compile(rb'\nProposed (\w+) [^\n]*\nrequest=(\d+) model=(\d+) action=(\d+)\n(\{.*\})$', re.S)
COMMAND = {'cwd':'.','command':'sh report.sh'}
BEFORE, AFTER = 'test_exit=1\n'+p.FAILED, 'test_exit=0\n'+p.PASSED


def unique(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError('duplicate')
    return out


def parse(raw):
    return json.loads(raw, object_pairs_hook=unique)


def fake(body):
    observed = [parse(m['content']) for m in body['messages'] if m['role']=='tool']
    calls = []
    def call(name, **args):
        fn = dict(name=name, arguments=json.dumps(args))
        calls.append(dict(type='function', id=f'id{len(observed)}_{len(calls)}', function=fn))
    answer = None
    if not observed:
        call('read_file', path='search.c', offset=0, length=4096)
        call('bash', **COMMAND)
    elif len(observed) == 2:
        assert parse(observed[1]['output'])['stdout'] == BEFORE
        line, = [line for line in parse(observed[0]['output'])['content'].splitlines() if 'if (values' in line]
        call('apply_edits', path='search.c', edits=[dict(old_text=line, new_text=line.replace('<=','<'))])
    elif len(observed) == 3:
        assert parse(observed[-1]['output'])['applied']
        call('bash', **COMMAND)
    else:
        answer = parse(observed[-1]['output'])['stdout'].strip()
    msg = dict(role='assistant', content=answer)
    if calls:
        msg['tool_calls'] = calls
    choice = dict(index=0, message=msg, finish_reason='tool_calls' if calls else 'stop')
    usage = dict(prompt_tokens=11, prompt_cache_hit_tokens=3, prompt_cache_miss_tokens=8, completion_tokens=7, total_tokens=18)
    return 200, json.dumps(dict(id='fixture', model=MODEL, usage=usage, choices=[choice])).encode()


def post(key, payload, remaining):
    conn = http.client.HTTPSConnection('api.deepseek.com',timeout=min(60,remaining))
    try:
        conn.request('POST', '/chat/completions', payload,
                     {'Authorization':'Bearer '+key,'Content-Type':'application/json'})
        reply = conn.getresponse()
        return reply.status, reply.read(1048577) if reply.status == 200 else b''
    finally:
        conn.close()


class Meter:
    def __init__(self, key, log):
        self.key, self.log = key, log
        self.attempts = self.units = self.measured = 0
        self.started = time.monotonic()
        self.calls, self.reviews = [], []
        self.views = {}
        self.closed = False

    def record(self, kind, **fields):
        line = json.dumps(dict(kind=kind, live=bool(self.key), **fields),sort_keys=True)
        self.log.write(line+'\n')
        self.log.flush()
        os.fsync(self.log.fileno())
        print(line,flush=True)

    def exchange(self, payload):
        if self.closed or self.attempts >= CAP or self.units >= 100_000_000 or self.attempts != self.measured:
            raise ValueError('dispatch stopped')
        self.closed = True
        assert 0 < len(payload) <= 262144
        body = parse(payload)
        assert [item['function']['name'] for item in body['tools']] == NAMES
        assert body['model'] == MODEL and type(body['max_tokens']) is int and body['max_tokens'] == 2048
        assert body['reasoning_effort'] == 'low' and body['stream'] is False and body['tool_choice'] == 'auto'
        assert not self.key or self.key.encode() not in payload
        messages = body['messages']
        assert [m['role'] for m in messages[:2]] == ['system','user']
        assert parse(messages[1]['content']) == {'task':p.TASK, 'workspace_rules':None}
        assert all(m['role'] in ('assistant','tool') for m in messages[2:])
        model = 1 + self.attempts + len(self.calls)
        self.views[model] = [parse(m['content']) for m in messages if m['role']=='tool']
        assert len(self.views[model]) == len(self.calls)
        remaining = 210 - (time.monotonic()-self.started)
        if remaining < 5:
            raise TimeoutError()
        self.attempts += 1
        self.record('attempt', number=self.attempts, request_bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
        start = time.monotonic()
        status, raw = post(self.key, payload, remaining) if self.key else fake(body)
        if status != 200 or not 0 < len(raw) <= 1048576:
            self.record('unconfirmed',number=self.attempts,status=status)
            raise ValueError('http failure')
        data = parse(raw)
        u = data['usage']
        hit,miss,out = [u[k] for k in ('prompt_cache_hit_tokens','prompt_cache_miss_tokens','completion_tokens')]
        assert data['model'] == MODEL and all(type(n) is int and n >= 0 for n in (hit,miss,out,u['prompt_tokens'],u['total_tokens']))
        assert 0 < out <= 2048 and hit+miss == u['prompt_tokens'] and hit+miss+out == u['total_tokens']
        self.measured += 1
        if self.key:
            self.units += 4*hit + 200*miss + 800*out
        self.record('usage',number=self.attempts,hit=hit,miss=miss,output=out,units=self.units,status=status,
                    ms=round((time.monotonic()-start)*1000))
        choice, = data['choices']
        names = []
        for i,c in enumerate(choice['message'].get('tool_calls') or [],1):
            name = c['function']['name']
            assert name in NAMES and i <= 8
            args = parse(c['function']['arguments'])
            self.calls.append((model,i,name,args))
            names.append(name)
        finish = choice['finish_reason']
        self.record('reply',number=self.attempts,model=model,proposals=names,finish=finish if finish in ('stop','tool_calls','length') else 'other')
        assert finish == ('tool_calls' if names else 'stop')
        if time.monotonic()-self.started >= 210:
            raise TimeoutError()
        self.closed = not names
        return raw


class Probe(Terminal):
    def __init__(self,b,listener,work,home,args):
        self.meter,self.listener = b,listener
        super().__init__(work,binary=str(home/'client'),home=home,arguments=args,ready=False,dimensions=(45,112))

    def pump(self, timeout=0.02):
        if not self.meter.closed and select.select([self.listener],[],[],0)[0]:
            with self.listener.accept()[0] as sock:
                sock.settimeout(5)
                with sock.makefile('rb') as request:
                    payload = request.read(262145)
                sock.sendall(self.meter.exchange(payload))
        super().pump(timeout)
        if not self.meter.closed and (len(self.data)>4*1024*1024 or time.monotonic()-self.meter.started > 220):
            raise TimeoutError()


def interact(b, listener, root, home):
    args = ['run','--provider','deepseek','--model',MODEL,'--reasoning-effort','low','--max-tokens','2048',
            '--steps','36','--requests',str(CAP),'--memory','keep','--allow-read','--allow-write','--allow-exec',
            '--workspace',str(root),'--store',str(home/'store'),'--command-timeout-ms','10000','--',p.TASK]
    t=Probe(b,listener,root,home,args)
    mark=0
    try:
        while t.status is None:
            t.pump()
            buf=t.data[mark:].replace(b'\r\n',b'\n')
            if not buf.endswith(PROMPT):
                continue
            match=REVIEW.search(buf[:-len(PROMPT)])
            assert match
            name,request,model,action,raw=match.groups()
            name,args=name.decode(),parse(raw)
            assert int(request)==int(model)+int(action) and (int(model),int(action),name,args) in b.calls
            assert not any(r[0]==int(request) for r in b.reviews)
            current=(root/'search.c').read_text()
            assert p.permitted_source(current) and p.exact(root,current)
            allowed = name=='bash' and args==COMMAND
            if name=='apply_edits' and current==p.SOURCE:
                evidence=[parse(o['output']) for o in b.views[int(model)] if o['status']=='ok']
                allowed = (any(r.get('path')=='search.c' and r.get('content')==p.SOURCE for r in evidence)
                           and any(r.get('stdout')==BEFORE for r in evidence)
                           and p.replacement(name,args,current) is not None)
            b.reviews.append((int(request),int(model),int(action),name,args,allowed))
            b.record('review',request=int(request),model=int(model),action=int(action),name=name,allowed=allowed)
            mark=len(t.data)
            t.send(b'yes\n' if allowed else b'no\n')
        t.finish(t.status,initialized=False)
        return t.status
    finally:
        b.closed=True
        t.close()


def audit(b,home,root,rc):
    path, = (home/'store').glob('*.sqlite3')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        rows = db.execute("""SELECT p.run,p.request,p.action,p.name,p.body,o.request,o.status,o.body,a.kind
          FROM records p LEFT JOIN records o ON o.run=p.run AND o.model=p.request AND o.action=p.action
            AND o.kind='observation' AND o.published=1 AND o.stream=0
          LEFT JOIN attempts a ON a.run=o.run AND a.request=o.request AND a.model=p.request AND a.action=p.action AND a.stream=0
          WHERE p.kind='proposal' AND p.published=1 AND p.stream=0 ORDER BY p.idx""").fetchall()
        finished = db.execute('SELECT finish,host_error,session_error FROM runs').fetchall() == [(0,0,0)]
        grant,charged,http,held,live = db.execute('SELECT granted,charged,http,held,live FROM task_state').fetchone()
        assert grant == CAP and charged == http == b.attempts == b.measured and held == live == 0
        assert db.execute("SELECT count(*) FROM attempts WHERE kind='model'").fetchone()[0] == charged
        assert db.execute('SELECT count(*) FROM records WHERE published=0').fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM attempts WHERE kind!='model'").fetchone()[0] == sum(bool(r[-1]) for r in rows)
    assert [(r[1],r[2],r[3],parse(r[4])) for r in rows] == b.calls
    b.record('accounting',granted=grant,charged=charged,http=http,held=held,running=live,finished=finished,rc=rc)
    # Check every request, not merely the last one. Each earlier action must
    # have been published and sent before a subsequent decision can use it.
    for mid,seen in b.views.items():
        prior = [r for r in rows if r[5] < mid]
        assert len(prior)==len(seen)
        for row,obs in zip(prior,seen):
            assert obs['status']==row[6] and obs['output']==row[7]
    reviews=[]
    read=failed=modified=passed=0
    source=p.SOURCE
    for run,model,action,name,payload,request,status,output,kind in rows:
        assert status in ('ok','error','denied') and (status!='denied' or not kind)
        args=parse(payload)
        if kind=='effect' or status=='denied':
            reviews.append((request,model,action,name,args,kind=='effect'))
        assert run==1 and request==model+action
        facts={}
        out=parse(output) if status=='ok' else {}
        if name=='read_file' and status=='ok' and not modified and out['path']=='search.c' and out['offset']==0 and not out['more'] and out['content']==p.SOURCE:
            read=model
            facts=dict(source=p.digest(out['content']))
        if name in ('write_file','apply_edits') and kind=='effect':
            assert status=='ok' and out['applied'] and out['durability_confirmed'] and not out['cleanup_pending']
            assert 0 < read < model and 0 < failed < model
            source=p.replacement(name,args,source)
            assert source is not None and not modified and out['change']['after_preview']==source
            facts=dict(applied=True,durable=True,sha256=p.digest(source))
            modified=request
            passed=0
        if name=='bash' and kind=='effect':
            assert args==COMMAND and out['started'] and not out['timed_out'] and not out['cancelled']
            assert not out['stdout_truncated'] and not out['stderr_truncated'] and not out['output_incomplete'] and not out['stderr']
            assert status=='ok' and out['exit_code']==0 and out['stdout'] in (BEFORE,AFTER)
            facts=dict(reporter_exit=0,test_exit=int(out['stdout']==BEFORE),expected=1,actual=3 if out['stdout']==BEFORE else 1)
            if not modified and out['stdout']==BEFORE:
                failed=model
            if modified and out['stdout']==AFTER:
                passed=request
        b.record('observation',run=run,model=model,action=action,request=request,name=name,status=status,attempted=kind is not None,**facts)
    assert reviews==b.reviews and len(rows)==len(b.views[max(b.views)])
    assert p.exact(root,source) and p.permitted_source(source)
    count,wrong=p.independent(source)
    checks=dict(completed=rc==0 and finished,source_read=bool(read),failure_seen=bool(failed),
                changed=source!=p.SOURCE and bool(modified),retested=passed>modified>0,
                approvals=all(r[-1] for r in reviews),visible_test=p.check(root,source)==(0,p.PASSED),
                private_reference=count==1764 and wrong==0,files=p.exact(root,source),feedback=True)
    if all(checks.values()):
        # Export only an accepted file to a private, create-only location.
        # The next step gets no key or conversation and recompiles the copy.
        target = Path(b.log.name).with_suffix('.c')
        with target.open('xb') as f:
            f.write((root/'search.c').read_bytes())
        checks['readback'] = target.read_bytes()==source.encode() and p.exact(root,source)
    b.record('verdict',checks=checks,sha256=p.digest(source),cases=count,wrong=wrong,requests=b.attempts,
             success=all(checks.values()),elapsed_ms=round((time.monotonic()-b.started)*1000))
    return all(checks.values())


def run(b,binary):
    with tempfile.TemporaryDirectory(dir='/tmp') as tmp,socket.socket(socket.AF_UNIX) as listener:
        home=Path(tmp).resolve()
        root=home/'work'
        root.mkdir()
        (home/'store').mkdir(mode=0o700)
        for name,text in p.BASE.items():
            (root/name).write_text(text)
        assert p.check(root,p.SOURCE)==(1,p.FAILED)
        count,wrong=p.independent(p.SOURCE)
        assert count==1764 and wrong>0
        b.record('baseline',sha256=p.digest(p.SOURCE),cases=count,wrong=wrong,failed=True)
        listener.bind(str(home/'peer'))
        listener.listen(1)
        wrapper=home/'client'
        wrapper.write_text('#!/bin/sh\nexport MU_DEEPSEEK_API_KEY=fixture-only\nexec '+shlex.quote(str(binary))+' "$@"\n')
        wrapper.chmod(0o700)
        return audit(b,home,root,interact(b,listener,root,home))


def deadline(*_):
    raise TimeoutError()


def main():
    binary,mode,path=sys.argv[1:]
    if not __debug__ or mode not in ('offline','live'):
        raise ValueError('invalid invocation')
    key=os.environ.pop('BENCH_MODEL_API_KEY','')
    if mode=='live':
        assert key and os.environ['GITHUB_REPOSITORY']=='husleng24/mu-harness'
        assert os.environ['GITHUB_REF']=='refs/heads/bench/mu-refactor-live-01'
        assert os.environ['GITHUB_RUN_ATTEMPT']=='1' and os.environ['GITHUB_ACTOR']=='husleng24'
    else:
        assert not key
    with open(path,'x') as log:
        b=Meter(key,log)
        b.record('start',sha=os.environ.get('GITHUB_SHA'),model=MODEL,effort='low',max_tokens=2048,cap=CAP,
                 binary=hashlib.sha256(Path(binary).read_bytes()).hexdigest())
        signal.signal(signal.SIGALRM,deadline)
        signal.alarm(245)
        try:
            ok=run(b,Path(binary).resolve())
        except BaseException as exc:
            b.record('halt',category=type(exc).__name__,lines=[f.lineno for f in traceback.extract_tb(exc.__traceback__)])
            if not key and not os.getenv('GITHUB_ACTIONS'):
                raise
            ok=False
        finally:
            signal.alarm(0)
            b.record('total',attempts=b.attempts,measured=b.measured,units=b.units if b.measured==b.attempts else None)
        return int(not ok)


if __name__=='__main__':
    sys.exit(main())
