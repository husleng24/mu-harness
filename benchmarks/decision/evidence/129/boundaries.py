"""Boundary probes for the output prototype. Use local fixtures only."""
import os
import sys
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import capacity as a
import tool_study as t

def inventory():
    def cost(b):
        return 4 if b==92 else 2 if b in (9,10,13,34) else 1 if 32<=b<=126 else 5
    root=t.BASE/"main"
    for ext in ((".h",".c"),(".py",),(".md",)):
        rows=[]
        for p in root.rglob("*"):
            if not p.is_file() or p.suffix not in ext or "third_party" in p.parts: continue
            b=p.read_bytes()
            try:
                can_text=bool(b.decode("utf-8")) and all(x>=32 or x in (9,10,13) for x in b)
            except UnicodeDecodeError:
                can_text=False
            text_size=len(b)+sum(b.count(bytes((n,))) for n in (9,10,13,34,92))
            text_size=text_size if can_text and not b.isascii() else 10**9
            rows.append((len(b),sum(map(cost,b)),text_size))
        for n in (2,4,8,12,16):
            yield dict(kind="inventory",extensions=list(ext),files=len(rows),kib=n,
                       escaped=sum(length<=n*1024 and c<=20480 for length,c,z in rows),
                       text=sum(length<=n*1024 and min(c,z)<=20480 for length,c,z in rows))


def pages(root):
    for size,label in ((12288,"fits"),(12289,"over")):
        p=root/"log"
        p.write_bytes(b"Z"*size)
        result,obs=a.drive(root,"host-text",a.scripted(["cat log"]))
        out=obs[0]
        assert a.capture(out)==b"Z"*(size if size==12288 else 2048)
        yield dict(kind="threshold",bytes=size,received=len(a.capture(out)),truncated=out["stdout_truncated"])
    # Same logged result must be paged without invoking the command again.
    p.write_bytes(b"Z"*100000+b"END")
    def single():
        info,=yield [t.c.command("cat log")]
        p.unlink()
        job=info["log_job"]
        page,=yield [("read_job",dict(job=job,stream="stdout",offset=100000,limit=3))]
        assert page["escaped_bytes"]=="END"
        lost,=yield [("read_job",dict(job=job,stream="stdout",offset=2048,limit=3))]
        assert lost["start"]==100003-65536 and lost["overwritten_bytes"]==lost["start"]-2048
    result,obs=a.drive(root,"host-text",single())
    assert result["complete"] and len(obs)==3
    yield dict(kind="log_range",head=len(a.capture(obs[0])),tail="END",gap=obs[2]["overwritten_bytes"])
    # Use completed text, invalid UTF-8, controls and different stream sizes to check the chosen encoding.
    good=('世界\\ok\n\t"\U0001F30E'*389).encode()
    for i,(x,y,status,expect) in enumerate(((good,b"",0,True),(b"",good,0,True),(good,b"TAIL",7,True),
            (good,b"\0",0,False),(good,b"\xc0\x80",0,False),(b"\xf4\x90\x80\x80",good,7,False),
            (b"\xed\xa0\x80",good,7,False),(good,b"\x1b",0,False),(b"\":\xff"*1234,good,7,False),
            (b"a"*39001,good,7,False),("中".encode()*3500,"文".encode()*3500,0,False))):
        (root/"out").write_bytes(x)
        (root/"err").write_bytes(y)
        result,obs=a.drive(root,"host-text",a.scripted([f"cat out; cat err >&2; exit {status}"]))
        r=obs[0]
        direct=r["encoding"]=="utf-8"
        assert result["complete"] and r["exit_code"]==status and direct==expect
        for key,original in (("stdout",x),("stderr",y)):
            delivered=r[key].encode("utf-8") if direct else a.data(r[key])
            assert original[:len(delivered)]==delivered
            cut=len(delivered)<len(original)
            assert r[key+"_truncated"]==cut
            if cut and status:
                tail=r[key+"_tail"]
                assert len(delivered)+tail["omitted_bytes"]+len(a.data(tail["text"]))==len(original)
                assert original.endswith(a.data(tail["text"]))
        yield dict(kind="encoding",case=i,utf8=direct,encoded=t.size(r),status=status)
    for size,width in ((11000,2),(11000,4),(11000,8)):
        (root/"log").write_bytes(b"X"*size)
        def workload():
            for _ in range(9):
                records=yield [t.c.command("cat log")]*width
                assert len(records)==width
        for mode in ("checkpoint","decision"):
            for variant in ("host-2","host-text","host-group"):
                result,obs=a.drive(root,variant,workload(),mode)
                yield dict(kind="dense",engine=variant,batch=width,bytes=size,mode=mode,
                           full_observations=sum(len(a.capture(x))==size for x in obs),**result)
    def previous_log():
        raw=yield [t.c.command("cat log")]*4
        assert [len(a.capture(x)) for x in raw]==[11000,2048,2048,2048]
        for i in (1,3):
            answer,=yield [("read_job",dict(job=raw[i]["log_job"],stream="stdout",offset=2048,limit=16))]
            if i==1:
                assert "expired" in str(answer)
            else:
                assert answer["escaped_bytes"]=="X"*16
    result,obs=a.drive(root,"host-group",previous_log())
    yield dict(kind="batch_log",older_expired=True,latest_recovered=True,**result)


def paired():
    for name in ("only-2","only-text","only-group"):
        t.peer=lambda _:a.pages/name
        for project in ("invoice","theme","long"):
            for side in (0,1):
                r=t.run_one("only",project,side)
                assert r["delivery"]
                yield dict(kind="rerun",engine=name,project=project,side=side,
                           **{s:r[s] for s in ("delivery","requests","request_bytes","actions_id","approvals")})

if __name__=="__main__":
    if not __debug__:raise SystemExit("Assertions required")
    with TemporaryDirectory() as d:
        for seq in (inventory(),pages(Path(d)),paired()):
            for item in seq:
                print(t.compact(item),flush=True)
