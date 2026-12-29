"""Post-run audit of two frozen ledgers. Never call a model or grade a new run."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import project as p

SHA = '78d5b04fab9c91a94dadcf603b1524cc9eda213a'
HASHES = {
    'offline.jsonl': '1cc13eac295eff39f4c6a3943f50aa3da9287a0e52182aa57b3ebfe54ed95027',
    'live.jsonl': 'a31d7dba4188e538118a845019d26eef5ba9ec6caf6c386303ce381f876cc8b9',
    'project.py': '59cb2ed1f9484c1484bb10ce1e994aa34fe179853ca448a128d825524f39213c',
}


def audit(rows, live, sha):
    if not __debug__:
        raise RuntimeError('assertions required')
    assert rows and all(row['live'] is live for row in rows)
    def of(kind):
        return [r for r in rows if r['kind']==kind]
    start, = of('start')
    total, = of('total')
    assert rows[0]==start and rows[-1]==total and start['sha']==sha
    assert not of('halt') and not of('unconfirmed')
    assert (start['cap'], start['model'], start['effort'], start['max_tokens']) == (8,'deepseek-flash','low',2048)
    count=total['attempts']
    assert 0<count<=8 and count==total['measured']
    trace=[r for r in rows if r['kind'] in ('attempt','usage','reply')]
    assert len(trace)==3*count
    hit=miss=output=units=ms=size=0
    model=1
    ids=[]
    for i in range(count):
        request,usage,reply=trace[3*i:3*i+3]
        assert [r['kind'] for r in (request,usage,reply)]==['attempt','usage','reply']
        assert all(r['number']==i+1 for r in (request,usage,reply))
        assert units<100_000_000 and usage['status']==200
        assert all(type(usage[k]) is int and usage[k]>=0 for k in ('hit','miss','output','ms'))
        assert 0<usage['output']<=2048 and 0<request['request_bytes']<=262144
        hit+=usage['hit']; miss+=usage['miss']; output+=usage['output']
        ms+=usage['ms']; size+=request['request_bytes']
        units=4*hit+200*miss+800*output if live else 0
        assert usage['units']==units and reply['model']==model
        assert reply['finish']==('stop' if i==count-1 else 'tool_calls')
        names=reply['proposals']
        assert bool(names)==(i<count-1)
        ids.extend((model,j,model+j,name) for j,name in enumerate(names,1))
        model+=1+len(names)
    assert units==total['units'] and model-1<=36
    account,=of('accounting')
    assert account['finished'] and account['rc']==account['held']==account['running']==0
    assert account['charged']==account['http']==count and account['granted']==8
    obs=of('observation')
    reviews=of('review')
    def ident(r):
        return r['model'],r['action'],r['request'],r['name']
    assert [ident(r) for r in obs]==ids
    assert [ident(r) for r in reviews]==[ident(r) for r in obs if r['name']!='read_file']
    assert all(r['allowed'] for r in reviews)
    # Preserve the original all-OK gate as a separate result. An unsuccessful
    # optional read is an observation, not source evidence or an effect.
    all_ok = all(r['run']==1 and r['attempted'] and r['status']=='ok' for r in obs)
    read_errors = []
    for row in obs:
        assert row['run']==1 and row['attempted'] is True
        if row['status']!='ok':
            assert row['name']=='read_file' and row['status']=='error' and 'source' not in row
            read_errors.append(row['request'])
    assert all(r['name'] in ('read_file','apply_edits','bash') for r in obs)
    edit,=[r for r in obs if r['name']=='apply_edits']
    assert edit['applied'] and edit['durable']
    baseline,=of('baseline')
    assert baseline['sha256']==p.digest(p.SOURCE) and baseline['failed'] and (baseline['cases'],baseline['wrong'])==(1764,630)
    assert any(r['name']=='read_file' and r['status']=='ok' and r['request']<edit['model']
               and r.get('source')==baseline['sha256'] for r in obs)
    tests = [r for r in obs if r['name']=='bash']
    assert all(r['reporter_exit']==0 and r['expected']==1 for r in tests)
    assert any(r['request']<edit['model'] and r['test_exit']==1 and r['actual']==3 for r in tests)
    assert any(r['request']>edit['request'] and r['test_exit']==0 and r['actual']==1 for r in tests)
    result, = of('verdict')
    required={'completed','source_read','failure_seen','changed','retested','approvals','visible_test',
              'private_reference','files','feedback','readback'}
    assert result['checks']==dict.fromkeys(required,True) and result['success']
    assert result['sha256']==edit['sha256'] and result['requests']==count and (result['cases'],result['wrong'])==(1764,0)
    return dict(live=live,sha=sha,requests=count,cache_hit=hit,cache_miss=miss,output=output,total=hit+miss+output,
                estimate_cny=f'{units//100000000}.{units%100000000:08d}' if live else None,service_ms=ms,
                request_bytes=size,actions=len(ids),reviews=len(reviews),delivery_sha256=result['sha256'],
                all_actions_ok=all_ok,read_errors=read_errors)


def recheck():
    for name, digest in HASHES.items():
        if hashlib.sha256((HERE/name).read_bytes()).hexdigest()!=digest:
            raise ValueError('changed evidence: '+name)
    def load(name):
        return [json.loads(line) for line in (HERE/name).read_text().splitlines()]
    control, measured = load('offline.jsonl'), load('live.jsonl')
    offline = audit(control, False, SHA)
    report = audit(measured, True, SHA)
    assert control[0]['binary']==measured[0]['binary'] and offline['all_actions_ok']
    assert not report['all_actions_ok'] and report['read_errors']==[3]
    # The private runner copy was not uploaded. Rebuild the preflight fixture,
    # and test it only after matching both independent source digests.
    source = p.SOURCE.replace('<=', '<')
    assert p.digest(source)==offline['delivery_sha256']==report['delivery_sha256']
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, text in p.BASE.items():
            (root/name).write_text(text)
        assert p.check(root,p.SOURCE)==(1,p.FAILED) and p.independent(p.SOURCE)==(1764,630)
        (root/'search.c').write_text(source)
        assert p.check(root,source)==(0,p.PASSED)
        assert p.independent(source)==(1764,0) and p.exact(root,source)
    return dict(report, workflow='failure', post_step_recompiled_delivery=False, matched_preflight_cases=1764)


if __name__=='__main__':
    print(json.dumps(recheck(),sort_keys=True))
