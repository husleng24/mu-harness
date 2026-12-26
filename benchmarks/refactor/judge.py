"""Check redacted facts and recompile a private delivery without model access."""
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project as p


def audit(rows, live, sha):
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
    assert all(r['run']==1 and r['attempted'] and r['status']=='ok' for r in obs)
    assert all(r['name'] in ('read_file','apply_edits','bash') for r in obs)
    edit,=[r for r in obs if r['name']=='apply_edits']
    assert edit['applied'] and edit['durable']
    baseline,=of('baseline')
    assert baseline['sha256']==p.digest(p.SOURCE) and baseline['failed'] and (baseline['cases'],baseline['wrong'])==(1764,630)
    assert any(r['request']<edit['model'] and r.get('source')==baseline['sha256'] for r in obs)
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
                request_bytes=size,actions=len(ids),reviews=len(reviews),delivery_sha256=result['sha256'])


def verify(log,mode,sha,delivery):
    assert mode in ('live','offline') and 'BENCH_MODEL_API_KEY' not in os.environ
    report=audit([json.loads(line) for line in log.read_text().splitlines()],mode=='live',sha)
    data=delivery.read_bytes()
    source=data.decode()
    assert p.permitted_source(source) and p.digest(source)==report['delivery_sha256']
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        for name,text in p.BASE.items():
            (root/name).write_text(text)
        assert p.check(root,p.SOURCE)==(1,p.FAILED)
        (root/'search.c').write_bytes(data)
        assert p.check(root,source)==(0,p.PASSED)
        assert p.independent(source)==(1764,0) and p.exact(root,source)
    return dict(report,accepted=True,independent_cases=1764)


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    path=Path(sys.argv[1])
    print(json.dumps(verify(path,sys.argv[2],os.getenv('GITHUB_SHA'),path.with_suffix('.c')),sort_keys=True))
