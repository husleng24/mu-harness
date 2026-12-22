"""One bounded Flash/low run. A single controller meters every HTTP attempt."""
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.extend(str(p) for p in (HERE,HERE.parent/"decision",HERE.parent/"live"))
import json
import os
import tempfile
import time

import flash123 as api
import proof116
import workspace123 as ws

LEVEL="workspace"
BRANCH="bench/evidence-flash-123-01"
TOOLS=["read_file","write_file","edit_file","run_process","find_paths","search_text"]
def tasks():
    for i,(kind,c) in enumerate(ws.items()):
        for profile in ws.PROFILES[::(-1 if i%2 else 1)]:
            yield dict(slot=f"dev-{i:02}-{profile}",index=i,kind=kind,tools=profile,
                       case=api.e.sha(api.e.compact(c)),model=api.MODEL,effort="low",
                       budget=dict(ws.BUDGET._asdict()),max_output=ws.TOTAL), c


def manifest():
    return api.manifest()+"".join(api.e.compact(m)+"\n" for m,_ in tasks())


def digest(file):
    return api.e.digest(file.read_bytes())


class Channel:
    """Preserve native Chat history. Keep a separate public projection for grading."""
    def __init__(self,meter,slot):
        self.meter=meter
        self.slot=slot
        self.used=0
        self.meta=[]

    def __call__(self,body,turn):
        start=time.monotonic()
        if turn!=len(self.meta) or turn>=ws.BUDGET.requests:
            raise api.Stop("turn_limit")
        names=[f["function"]["name"] for f in body["tools"]]
        if (set(body)!={"model","max_tokens","messages","tools","stream","reasoning_effort","tool_choice"}
                or body["model"]!="local" or body["reasoning_effort"]!="low" or body["tool_choice"]!="auto"
                or body["stream"] is not False or body["max_tokens"]!=ws.BUDGET.output
                or names not in (TOOLS,TOOLS+["read_evidence"])
                or not all(f["type"]=="function" for f in body["tools"])):
            raise api.Stop("unexpected_request")
        available=min(ws.BUDGET.output,ws.TOTAL-self.used)
        meta=dict(limit=available,seq=None)
        self.meta.append(meta)
        if available<=0:
            return dict(input=0,output=0),"generation_budget"
        req=dict(body,model=api.MODEL,max_tokens=available)
        resp=self.meter.post(self.slot,req)
        receipt=self.meter.event
        self.used+=receipt["output"]
        meta.update(seq=receipt["seq"],seconds=round(time.monotonic()-start,3))
        step=dict(input=receipt["input"],output=receipt["output"],prompt=receipt["request"],text="")
        try:
            choice,=resp["choices"]
            if choice["finish_reason"]=="length":
                return step,"generation_limit"
            step["text"]=ws.normalize(choice,turn)
            step["_native"]=resp
        except (KeyError,ValueError,RecursionError,TypeError):
            return step,"invalid_response"
        return step,None


def experiment(folder,peer,meter):
    result=api.assess(folder,meter)
    if result!="qualified":
        return result
    gate=api.audit(folder,LEVEL)
    if not gate["qualified"] or len(gate["events"])!=36 or gate["peak_units"]!=meter.units:
        raise api.Stop("gate")
    peer_hash=digest(peer)
    for start,case in tasks():
        meter.ensure()
        slot=start["slot"]
        with (folder/(slot+".jsonl")).open("x") as f:
            api.emit(f,dict(start,peer=peer_hash))
            channel=Channel(meter,slot)
            outcome=ws.trial(peer,case,start["tools"],channel)
            if outcome["peer"]!=peer_hash:
                raise api.Stop("changed_peer")
            # Persist only the fixed classifications, ordered receipts, counts and digests.
            api.emit(f,dict(start,**outcome))
            proof116.validate(case,outcome,start["tools"])
    return "workspace_complete"


def audit(folder,peer_hash):
    report=api.audit(folder,LEVEL)
    after={n:ev for n,ev in report["events"].items() if n>36}
    names={p.name for p in folder.glob("dev-*.jsonl")}
    assert report["qualified"] or not (after or names)
    rows=[]
    for start,case in tasks():
        slot=start["slot"]
        name=slot+".jsonl"
        if name not in names:
            break
        names.remove(name)
        records=api.load(folder/name)
        assert 1<=len(records)<=2 and records[0]==dict(start,peer=peer_hash)
        refs=[n for n,v in after.items() if v["slot"]==slot]
        assert not refs or refs==list(after)[:len(refs)]
        if len(records)==1:
            rows.append(dict(start,interrupted=True))
            for seq in refs:
                after.pop(seq)
            break
        row=records[1]
        assert all(row[k]==v for k,v in records[0].items())
        proof116.validate(case,row,start["tools"])
        calls=[t for t in row["trace"] if t["seq"] is not None]
        assert refs==[t["seq"] for t in calls]
        for trace in calls:
            event=after.pop(trace["seq"])
            assert event["event"]=="received" and trace["prompt"]==event["request"]
            assert trace["limit"]==event["max_tokens"]
            assert trace["input"]==event["input"] and trace["output"]==event["output"]
        rows.append(row)
    assert not names and not after
    report["work"]=rows
    return report


def trial(peer,out,send):
    out.mkdir()
    with (out/"http.jsonl").open("x") as journal:
        meter=api.Meter(journal,send,LEVEL)
        try:
            result=experiment(out,peer,meter)
        except api.Stop as exc:
            result=exc.code
        except Exception:
            result="internal_stop"
        header=dict(stop=result,started=meter.started,units=meter.units,peer=digest(peer),
                    manifest=api.e.sha(manifest()),max_calls=meter.max_calls,max_units=meter.max_cost)
        (out/"summary.json").write_text(api.e.compact(header)+"\n")
    verified=audit(out,header["peer"])
    assert len(verified["events"])==meter.started and verified["peak_units"]==meter.units
    return header


def main():
    if not __debug__:
        return 2
    if sys.argv[1:]==["manifest"]:
        print(manifest(),end="")
        return 0
    if len(sys.argv)!=4 or sys.argv[1]!="paid":
        return 2
    peer=Path(sys.argv[2]).resolve()
    root=Path(sys.argv[3]).resolve()
    key=os.environ.pop("BENCH_MODEL_API_KEY","").strip()
    required={"GITHUB_REPOSITORY":"husleng24/mu-harness","GITHUB_REF":"refs/heads/"+BRANCH,
              "GITHUB_EVENT_NAME":"push","GITHUB_RUN_ATTEMPT":"1","GITHUB_ACTOR":"husleng24",
              "TRIAL_CREATED":"true","GITHUB_ACTIONS":"true"}
    if not key or any(os.environ.get(k)!=s for k,s in required.items()):
        return 2
    if (HERE/"inputs.jsonl").read_bytes()!=manifest().encode():
        return 2
    if (root/"peer.txt").read_text().strip()!=digest(peer):
        return 2
    # Do not pass the workflow environment to the peer, Git or project commands.
    os.environ.clear()
    with tempfile.TemporaryDirectory() as home:
        os.environ.update(HOME=home,PATH="/usr/bin:/bin",LANG="C.UTF-8",GIT_CONFIG_NOSYSTEM="1",
                          GIT_CONFIG_GLOBAL="/dev/null",PYTHONDONTWRITEBYTECODE="1")
        def send(data):
            return api.runner.post(key,data,"mu-long")
        summary=trial(peer,root/"redacted",send)
        print("Closed",summary["stop"],summary["started"],summary["units"])
        return 0 if summary["stop"] in ("learn_failed","extra_failed","workspace_complete","cost_budget") else 1


if __name__=="__main__":
    try:
        rc=main()
    except Exception:
        print("Stopped before completion. Review redacted receipts only.")
        rc=1
    sys.exit(rc)
