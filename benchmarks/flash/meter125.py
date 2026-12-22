"""One metered provider, one request per model turn, no retries or raw logs."""
import http.client
import json
import time

import evidence_trial as e
import runner

MODEL="deepseek-flash"
PRIOR_CALLS=264
PRIOR_UNITS=49_516_976
MAX_CALLS=8*2*12
MAX_UNITS=10*runner.UNITS_PER_CNY-PRIOR_UNITS
assert MAX_CALLS+PRIOR_CALLS==456 and MAX_UNITS==950_483_024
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


class Meter:
    """All paid requests in one sequential process share the same journal and limits."""
    def __init__(self,stream,send):
        self.max_calls=MAX_CALLS
        self.max_cost=MAX_UNITS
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


def valid_digest(v):
    return isinstance(v,str) and len(v)==64 and all(i in "0123456789abcdef" for i in v)


def load(path):
    return [decode(line) for line in path.read_text().splitlines()]


def verify_events(folder):
    events=load(folder/"http.jsonl")
    result={}
    units=0
    for j in range(0,len(events),2):
        seq=1+j//2
        assert seq<=MAX_CALLS and units<MAX_UNITS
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
