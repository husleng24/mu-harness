"""Probe delivered bytes, exit evidence, approvals, and new pressure on the Chat request budget."""
import codecs
import csv
import json
from pathlib import Path
import os
import sys
from tempfile import TemporaryDirectory
import tool_study as t

base=t.BASE
pages=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else base/"out/pages"
KIB=(2,4,8,12,16,"auto","text","group")
def data(text):
    return codecs.escape_decode(text.encode("ascii"))[0]


def capture(output):
    return output["stdout"].encode("utf-8") if output["encoding"]=="utf-8" else data(output["stdout"])


def drive(root,label,program,mode="checkpoint"):
    only=label.startswith("only")
    path=pages/label
    if label=="main":
        path=t.peer("script")
    count=0
    status=[]
    calls=[]
    evidence=[]
    def act(body,turn):
        nonlocal count
        functions={f["function"]["name"] for f in body["tools"]}
        if only:
            assert functions=={"bash"}
        try:
            if not turn:
                batch=next(program)
            else:
                _,a,b=t.history(body)
                received=(a+b)[-count:]
                assert len(received)==count
                status.extend(r["status"] for r in received)
                outs=[dict(error=r["output"]) if r["status"]=="error" and r["output"]=="Unknown or expired job handle"
                      else json.loads(r["output"]) for r in received]
                assert all(len(r["output"].encode())<=32768 for r in received)
                evidence.extend(outs)
                batch=program.send(outs)
            assert all(x[0] in functions for x in batch)
            calls.append(batch)
            count=len(batch)
            return dict(text="".join(t.c.propose(*a) for a in batch)),None
        except StopIteration:
            return dict(text="Done"),None
    def approve(r):
        # Only deterministic fixture code submits actions. There is no external model.
        name,args=calls[r["turn"]-1][r["action"]-1]
        assert (name,args)==(r["name"],r["args"])
        assert name in ("bash","read_job")
        return True
    args=t.argv(path,root,"only" if only else "script",mode=mode)
    run=t.interact(args+["--","Inspect the requested text and report inaccessible bytes."],
                   act,approve,capture=True,chat=True)
    assert not run["error"]
    lengths=[t.size(a["request"]) for a in run["trace"]]
    reviews=len(run["reviews"])
    assert all(r["allowed"] for r in run["reviews"])
    assert reviews==sum(map(len,calls))
    if run["exit"]:
        assert run["answer"]=="Chat request exceeds byte capacity before transmission",run["diagnostic"][-450:]
    return dict(complete=not run["exit"],requests=len(lengths),approvals=reviews,peak=max(lengths),total=sum(lengths),
                observations=len(status),truncated=sum(bool(r.get("stdout_truncated") or r.get("stderr_truncated"))
                                                      for r in evidence)),evidence


def scripted(scripts):
    for command in scripts:
        yield [t.c.command(command)]


def read_every_byte(labels,files,only):
    for fn in labels:
        r,=yield [t.c.command("cat "+fn)]
        out=capture(r)
        assert not r["exit_code"] and not r["output_incomplete"]
        if r["stdout_truncated"]:
            if only:
                # Offset is the received raw length, not an assumed page length.
                while True:
                    x,=yield [t.c.command(f"tail -c +{len(out)+1} {fn}")]
                    part=capture(x)
                    assert not x["exit_code"] and part
                    out+=part
                    if not x["stdout_truncated"]:
                        break
            else:
                handle=r["log_job"]
                while True:
                    x,=yield [("read_job",dict(job=handle,stream="stdout",offset=len(out),limit=4096))]
                    assert x["start"]==len(out) and not x["overwritten_bytes"] and not x["incomplete"]
                    out+=data(x["escaped_bytes"])
                    if x["end"]==x["next"]:
                        break
        assert out==files[fn],(fn,len(out))


def trial_set(root):
    ledgers=t.c.fixture("long",0)["files"]
    fixtures={"plain":b"start\n"+b"line\n"*1800+b"FLAG=violet\n",
              "chinese":("备注"*1500+"\n").encode(),
              "mixed":(b"ab\\c\n\t\xfe\xff"*3000),
              "short":b"validated\n",
              "diagnostic":b"."*3000+b"FIRST_FAULT"+b"."*6000+b"SECOND_FAULT"+b"."*26000+b"LAST_ERROR\n"}
    fixtures.update({p:v.encode() for p,v in ledgers.items() if p.startswith("ledger/")})
    (root/"ledger").mkdir()
    for p,b in fixtures.items():
        (root/p).write_bytes(b)
    def row(label,kind,program,mode="checkpoint",**extra):
        result,obs=drive(root,label,program,mode)
        return dict(engine=label,kind=kind,mode=mode,**extra,**result),obs
    for label in ("main","naive"):
        res,obs=row(label,"preflight",scripted(["printf ok > attempted; printf ok"]))
        ran=(root/"attempted").exists()
        assert ran==(label=="main")==obs[0]["started"]
        if ran: (root/"attempted").unlink()
        assert obs[0]["error"]==("none" if ran else "result_allocation")
        yield dict(res,started=ran,receipt=obs[0]["error"])
    for n in KIB:
        label=f"host-{n}"
        long_n=2 if isinstance(n,str) else n
        for typ,labels in (("full",["plain"]),("unicode",["chinese"]),("mixed",["mixed"]),
                           ("18_tables",sorted(p for p in fixtures if p.startswith("ledger/")))):
            for single in (False,True):
                res,_=row(f"only-{n}" if single else label,typ,read_every_byte(labels,fixtures,single))
                yield res
        r,obs=row(label,"target_line",scripted(["grep -n '^FLAG=' plain"]))
        assert t.raw(obs[0])=="1802:FLAG=violet\n"
        yield r
        r,obs=row(label,"reduced_tables",scripted(
            ["""awk 'FNR==1 && NR>1 {print file,rows,total; total=0} {file=FILENAME; rows=FNR; total+=$2}
END{print file,rows,total}' ledger/*.tsv"""]))
        expected=[]
        for name in sorted(k for k in ledgers if k.startswith("ledger/")):
            rows=[int(x.split()[1]) for x in ledgers[name].splitlines()]
            expected.append(f"{name} {len(rows)} {sum(rows)}")
        assert t.raw(obs[0]).splitlines()==expected
        yield r
        r,obs=row(label,"fail",scripted(["cat diagnostic >&2; exit 7"]))
        out=obs[0]
        shown=data(out["stderr"])
        tail=data(out["stderr_tail"]["text"])
        assert out["exit_code"]==7 and out["stderr_truncated"] and out["error"]=="process_exit"
        assert shown==fixtures["diagnostic"][:1024*long_n] and tail==fixtures["diagnostic"][-256:]
        assert out["stderr_tail"]["omitted_bytes"]==len(fixtures["diagnostic"])-len(shown)-len(tail)
        yield dict(r,first=b"FIRST_FAULT" in shown,second=b"SECOND_FAULT" in shown,last=b"LAST_ERROR" in tail)
        for b,name in ((b"\xff","binary"),(b"Q","ascii"),(b'"',"quotes"),(b'\\',"backslash")):
            v=b*75000
            (root/"twice").write_bytes(v)
            for dual in (False,True):
                r,obs=row(label,"dual" if dual else "single",
                          scripted(["cat twice; "+("cat twice >&2; " if dual else "")+"exit 7"]))
                x=obs[0]
                assert x["started"] and x["exit_code"]==7 and not x["output_incomplete"]
                a=data(x["stdout"])
                assert len(a)<=long_n*1024 and x["stdout_truncated"]
                for stream in (("stdout","stderr") if dual else ("stdout",)):
                    assert data(x[stream])==v[:len(a)]
                    assert data(x[stream+"_tail"]["text"])==v[-256:]
                    assert x[stream+"_tail"]["omitted_bytes"]==len(v)-len(a)-256
                yield dict(r,content=name,visible_per_stream=len(a),encoded=t.size(x))
        for memory in ("checkpoint","decision"):
            for width in (1,2):
                def logs():
                    for turn in range(9):
                        outs = yield [t.c.command("cat diagnostic") for _ in range(width)]
                        for r in outs:
                            assert not r["exit_code"] and data(r["stdout"])==fixtures["diagnostic"][:long_n*1024]
                result,_=row(label,"logs",logs(),memory,batch=width)
                yield result

def historical():
    for filename in ("capture","position"):
        by={}
        for r in csv.DictReader((base/f"main/benchmarks/live/{filename}.csv").open()):
            by.setdefault(r["client"],[]).append(r)
        for key,items in by.items():
            assert len(items)==len({(r["task"],r["sample"]) for r in items})==30
            sums={field:sum(int(r[field]) for r in items) for field in ("reward","truncated","requests","input")}
            yield dict(kind=filename,engine=key,**sums,cny_per_pass=round(sum(float(r["cny"]) for r in items)/sums["reward"],4))


if __name__=="__main__":
    if not __debug__:raise SystemExit("Assertions required")
    with TemporaryDirectory() as td:
        for item in trial_set(Path(td)):
            print(t.compact(item),flush=True)
    for item in historical():
        print(t.compact(item))
