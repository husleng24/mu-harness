"""One metered provider, one decision per visible input, no retries or raw logs."""
from collections import Counter
import http.client
import json
from pathlib import Path
import time

import evidence_trial as e
import scope110
import runner

MODEL="deepseek-flash"
STAGES=("learn","extra")
LEVELS={"judgment":(36,2),"workspace":(468,10)}
LIMIT=4096


class Stop(Exception):
    """A fixed, public category. Never expose a response body or exception."""
    def __init__(self,code):
        self.code=code


def reject(value):
    raise ValueError("Not a finite number")


def decode(raw):
    return json.loads(raw,object_pairs_hook=e.agent.unique,parse_constant=reject)


def emit(f,row):
    print(e.compact(row),file=f,flush=True)


def usage(response,limit):
    if not isinstance(response,dict) or not isinstance(response.get("usage"),dict):
        raise Stop("missing_usage")
    u=response["usage"]
    counts=dict(model=response.get("model"),input=u.get("prompt_tokens"),output=u.get("completion_tokens"),
                hit=u.get("prompt_cache_hit_tokens"),miss=u.get("prompt_cache_miss_tokens"))
    if "total_tokens" in u:
        counts.update(total=u["total_tokens"])
    if not runner.billable_usage(counts) or counts["output"]>limit:
        raise Stop("unknown_usage")
    return counts


def decision_body(case):
    return dict(model=MODEL,messages=e.request(case["task"],case["files"])["messages"],
                stream=False,reasoning_effort="low",max_tokens=LIMIT)


def planned():
    for panel in STAGES:
        for index,c in enumerate(scope110.items(panel,"ordinary")):
            yield dict(slot=f"{panel}-{index:02d}",panel=panel,index=index,**e.manifest(c),
                       request=e.sha(e.compact(decision_body(c)))),c


def manifest():
    return "".join(e.compact(meta)+"\n" for meta,_ in planned())


class Meter:
    """All paid requests in one sequential process share the same journal and limits."""
    def __init__(self,stream,send,level):
        self.max_calls,cny=LEVELS[level]
        self.max_cost=cny*runner.UNITS_PER_CNY
        self.started=0
        self.units=0
        self.event=None
        self.halted=None
        self.stream=stream
        self.send=send

    def ensure(self):
        if self.halted:
            raise Stop(self.halted)
        if self.started>=self.max_calls:
            raise Stop("request_budget")
        if self.units>=self.max_cost:
            raise Stop("cost_budget")

    def post(self,slot,body):
        self.ensure()
        limit=body["max_tokens"]
        wire=e.compact(body).encode()
        if (body.get("model")!=MODEL or body.get("reasoning_effort")!="low" or body.get("stream") is not False
                or type(limit) is not int or not 1<=limit<=LIMIT or len(wire)>runner.LIMIT):
            raise Stop("unexpected_request")
        self.started+=1
        row=dict(slot=slot,seq=self.started,begin=int(time.time()),max_tokens=limit,
                 request=e.sha(wire.decode()),size=len(wire))
        self.halted="incomplete"
        emit(self.stream,dict(event="start",**row))
        start=time.monotonic()
        try:
            status,raw=self.send(wire)
            row["status"]=status
            if status!=200:
                raise Stop("http")
            if len(raw)>runner.LIMIT:
                raise Stop("capacity")
            reply=decode(raw.decode("utf-8"))
            row.update(usage(reply,limit))
        except (ValueError,TypeError,RecursionError,OSError,http.client.HTTPException,Stop) as exc:
            code=exc.code if isinstance(exc,Stop) else "unconfirmed"
            self.halted=code
            emit(self.stream,dict(event="stop",reason=code,elapsed_ms=round((time.monotonic()-start)*1000),**row))
            raise Stop(code) from None
        self.units+=runner.peak_units([row])
        self.event=dict(event="received",elapsed_ms=round((time.monotonic()-start)*1000),**row)
        emit(self.stream,self.event)
        self.halted=None
        return reply


def parse(reply):
    choices=reply.get("choices")
    if not isinstance(choices,list) or len(choices)!=1 or not isinstance(choices[0],dict):
        return {"error":"protocol"}
    choice=choices[0]
    if choice.get("finish_reason")=="length":
        return {"error":"generation_limit"}
    msg=choice.get("message")
    if not isinstance(msg,dict) or msg.get("role")!="assistant" or choice.get("index")!=0:
        return {"error":"protocol"}
    if msg.get("refusal") or choice.get("finish_reason") in ("sensitive","content_filter"):
        return {"error":"refusal"}
    text=msg.get("content")
    if (not isinstance(text,str) or choice.get("finish_reason")!="stop" or msg.get("tool_calls")
            or msg.get("function_call")):
        return {"error":"protocol"}
    try:
        return dict(answer=e.sha(text),chosen=e.fields(text))
    except (ValueError,RecursionError):
        return {"error":"format"}


def valid_digest(v):
    return isinstance(v,str) and len(v)==64 and all(i in "0123456789abcdef" for i in v)


def verdict(case,fields):
    if set(fields)=={"error"} and fields["error"] in ("format","refusal","generation_limit","protocol"):
        return fields["error"]
    if set(fields)!={"answer","chosen"} or not valid_digest(fields["answer"]):
        raise ValueError("Invalid decision")
    chosen=fields["chosen"]
    if (type(chosen) is not dict or set(chosen) not in ({"keep"},{"read"},{"path","content"})
            or not all(valid_digest(v) for v in chosen.values())):
        raise ValueError("Invalid redacted fields")
    return e.classify(case["expected"],chosen)


def assess(folder,meter):
    for stage in STAGES:
        complete=0
        for meta,c in planned():
            if meta["panel"]!=stage:
                continue
            meter.ensure()
            with (folder/(meta["slot"]+".jsonl")).open("x") as f:
                emit(f,meta)
                resp=meter.post(meta["slot"],decision_body(c))
                fields=parse(resp)
                result=verdict(c,fields)
                emit(f,dict(**meta,seq=meter.started,fields=fields,result=result))
                complete+=result=="correct"
        if complete!=18:
            return stage+"_failed"
    return "qualified"


def load(path):
    return [decode(line) for line in path.read_text().splitlines()]


def verify_events(folder,level):
    events=load(folder/"http.jsonl")
    attempts,limit=LEVELS[level]
    result={}
    units=0
    for j in range(0,len(events),2):
        seq=1+j//2
        assert seq<=attempts and units<limit*runner.UNITS_PER_CNY
        a=events[j]
        assert set(a)=={"slot","seq","begin","max_tokens","request","size","event"} and a["event"]=="start"
        assert a["seq"]==seq and valid_digest(a["request"])
        assert type(a["max_tokens"]) is int and 1<=a["max_tokens"]<=LIMIT
        assert type(a["size"]) is int and 0<a["size"]<=runner.LIMIT
        assert type(a["begin"]) is int
        if j+1==len(events):
            result[seq]=a
            break
        b=events[j+1]
        assert all(b[k]==v and type(b[k])==type(v) for k,v in a.items() if k!="event")
        assert type(b["elapsed_ms"]) is int and b["elapsed_ms"]>=0
        if b["event"]=="stop":
            assert j+2==len(events)
            assert b["reason"] in ("unconfirmed","http","capacity","missing_usage","unknown_usage")
            assert set(b)-set(a) in ({"reason","elapsed_ms"},{"reason","elapsed_ms","status"})
        else:
            assert b["event"]=="received" and b["status"]==200 and runner.billable_usage(b)
            assert (set(b)-set(a))-{"total"}=={"elapsed_ms","status","input","output","hit","miss","model"}
            assert b["output"]<=a["max_tokens"]
            units+=runner.peak_units([b])
        result[seq]=b
    return result,units


def audit(folder,level):
    """Recompute selection from registered inputs, disclosed fields and the metering journal."""
    if not __debug__:
        raise ValueError("Checks disabled")
    events,units=verify_events(folder,level)
    decisions=[]
    samples=sorted(p.name for p in folder.glob("*.jsonl") if p.name.startswith(("learn-","extra-")))
    finished=False
    for meta,c in planned():
        idx=len(decisions)+1
        name=meta["slot"]+".jsonl"
        if name not in samples:
            break
        assert not finished
        if meta["panel"]=="extra":
            assert sum(d["result"]=="correct" for d in decisions[:18])==18
        rows=load(folder/name)
        assert len(rows) in (1,2) and e.compact(rows[0])==e.compact(meta)
        ev=events.get(idx)
        if ev:
            expected=e.compact(decision_body(c)).encode()
            assert ev["request"]==meta["request"] and ev["size"]==len(expected)
            assert ev["slot"]==meta["slot"] and ev["max_tokens"]==LIMIT
        record=dict(**meta,seq=idx,result="interrupted")
        if len(rows)==2:
            assert ev and ev["event"]=="received"
            fields=rows[1]["fields"]
            record.update(fields=fields,result=verdict(c,fields))
            assert rows[1]==record
        else:
            finished=True
        decisions.append(record)
    assert len(samples)==len(decisions)
    qualified=(len(decisions)==36 and all(d["result"]=="correct" for d in decisions))
    if not qualified or level=="judgment":
        assert len(events)<=len(decisions)
    for i,ev in events.items():
        if i>len(decisions):
            assert qualified and level=="workspace" and ev["slot"].startswith("dev-")
    return dict(decisions=decisions,events=events,peak_units=units,qualified=qualified,
                groups={p:Counter(r["result"] for r in decisions if r["panel"]==p) for p in STAGES})
