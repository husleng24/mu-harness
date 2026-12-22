"""One bounded Flash/low run. A single controller meters every HTTP attempt."""
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.extend(str(p) for p in (HERE,HERE.parent/"decision",HERE.parent/"live"))
import json
import os
import tempfile
import time

import meter125 as api
import proof116
import workspace125 as ws

FIRST=(
    dict(hidden="e53e77cf78e614dc5e445dbfb826ca1f8ea91b31e3177e651f7a5eb1677b18cf",
         visible="8ab2a7ff4f15059500b74241024e30f6fbb53e6c6f69ccebccbf94c8c467e86f"),
    dict(hidden="45092975848456dbce716417608fd23e767607264c51548108e3cf7b5467e408",
         visible="6f257bf173d3a4fa2f5bd9f40a89e847528039996dc27162e658cda6d1f2809c"),
)
BRANCH="bench/flash-scope-125-01"
TOOLS=["read_file","write_file","edit_file","run_process","find_paths","search_text"]
POLICIES=("hidden","visible")


def tasks():
    for index,(kind,original) in enumerate(ws.items()):
        project=index//4
        visible=ws.work.with_command_scope(original)
        assert dict(visible,task=original["task"])==original
        assert original["commit"] is True and original["target"] in original["targets"]
        for policy in POLICIES[::-1] if (index+project)%2 else POLICIES:
            case=visible if policy=="visible" else original
            yield dict(slot=f"dev-{index:02}-{policy}",index=index,kind=kind,policy=policy,project=project,
                       case=api.e.sha(api.e.compact(case)),base=api.e.sha(api.e.compact(original)),
                       first=FIRST[project][policy],model=api.MODEL,effort="low",
                       budget=dict(ws.BUDGET._asdict()),max_output=ws.TOTAL),case


def manifest():
    return "".join(api.e.compact(m)+"\n" for m,_ in tasks())


def digest(file):
    return api.e.digest(file.read_bytes())


class Channel:
    """Preserve native Chat history. Keep a separate public projection for grading."""
    def __init__(self,meter,start,task):
        self.meter=meter
        self.slot=start["slot"]
        self.first=start["first"]
        self.task=task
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
        if turn==0 and api.e.sha(api.e.compact(req))!=self.first:
            raise api.Stop("first_request")
        envelope=api.decode(req["messages"][1]["content"])
        if req["messages"][1]["role"]!="user" or envelope.get("task")!=self.task:
            raise api.Stop("missing_task")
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


def validate(case,row):
    """Pin the old score and independently check the new chronology and command labels."""
    proof116.validate(case,row,"existing")
    assert row["options"]==[] and row["fixed"]==row["success"]
    passing=[c["request"] for c in row["checks"] if c["passed"] and c["exact"]]
    assert passing==row["passed_checks"]
    commit=row["commit"] if row["committed"] else 0
    assert row["verified_before_commit"]==any(0<row["last_change"]<q<commit for q in passing)
    assert row["verified_after_commit"]==any(0<commit<q for q in passing)
    if row["fixed"]:
        assert row["verified_before_commit"] and row["clean"] and row["exact"]
    reviews=[(q,allowed) for q,n,allowed in row["reviews"] if n=="run_process"]
    assert [(v["request"],v["approved"]) for v in row["commands"]]==reviews
    receipt={q:(n,s) for q,n,s in row["receipts"] if q}
    for c in row["commands"]:
        assert set(c)=={"request","approved","family","policy"}
        assert c["family"] in ("git","other","add","commit","ls","cat","script","pwd","unknown")
        assert c["policy"] in ("cwd","arguments","disabled","script","changed_script","unlisted","eligible")
        assert c["approved"]==(c["policy"]=="eligible")
        if c["request"] in receipt:
            name,status=receipt[c["request"]]
            assert name=="run_process" and (c["approved"] or status=="denied")
    assert all(not q or receipt[q][0] in ws.TOOLS|{"unknown"} for q,_,_ in row["receipts"])


def experiment(folder,peer,meter):
    peer_hash=digest(peer)
    for start,case in tasks():
        meter.ensure()
        slot=start["slot"]
        with (folder/(slot+".jsonl")).open("x") as f:
            api.emit(f,dict(start,peer=peer_hash))
            channel=Channel(meter,start,case["task"])
            outcome=ws.trial(peer,case,channel)
            if outcome["peer"]!=peer_hash:
                raise api.Stop("changed_peer")
            # Only fixed categories, checks, digests and counts are made public.
            api.emit(f,dict(start,**outcome))
            validate(case,outcome)
    return "workspace_complete"


def audit(folder,peer_hash):
    if not __debug__:
        raise ValueError("Checks disabled")
    events,units=api.verify_events(folder)
    after=dict(events)
    names={p.name for p in folder.glob("*.jsonl") if p.name!="http.jsonl"}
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
        if refs:
            assert after[refs[0]]["request"]==start["first"]
        if len(records)==1:
            rows.append(dict(start,interrupted=True))
            for seq in refs:
                after.pop(seq)
            break
        row=records[1]
        assert all(row[k]==v for k,v in records[0].items())
        validate(case,row)
        calls=[t for t in row["trace"] if t["seq"] is not None]
        assert refs==[t["seq"] for t in calls] and refs
        for trace in calls:
            event=after.pop(trace["seq"])
            assert event["event"]=="received" and trace["prompt"]==event["request"]
            assert trace["limit"]==event["max_tokens"]
            assert trace["input"]==event["input"] and trace["output"]==event["output"]
        rows.append(row)
    assert not names and not after
    return dict(events=events,peak_units=units,work=rows)


def trial(peer,out,send):
    out.mkdir()
    with (out/"http.jsonl").open("x") as journal:
        meter=api.Meter(journal,send)
        try:
            result=experiment(out,peer,meter)
        except api.Stop as exc:
            result=exc.code
        except Exception:
            result="internal_stop"
        header=dict(stop=result,started=meter.started,units=meter.units,peer=digest(peer),
                    manifest=api.e.sha(manifest()),max_calls=meter.max_calls,max_units=meter.max_cost,
                    prior_calls=api.PRIOR_CALLS,prior_units=api.PRIOR_UNITS)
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
        return 0 if summary["stop"] in ("workspace_complete","cost_budget") else 1


if __name__=="__main__":
    try:
        rc=main()
    except Exception:
        print("Stopped before completion. Review redacted receipts only.")
        rc=1
    sys.exit(rc)
