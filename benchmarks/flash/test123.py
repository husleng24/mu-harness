"""Deterministic control cases. No credentials, no network, no saved reply text."""
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import run123 as run

import io
import json
import tempfile
import unittest

from repository import propose
from selection import read
from test_evidence_workspace import FollowOrder
from terminal import chat_packet
import agent
import proof116
import flash123 as api

PRIVATE="SYNTHETIC_CONTEXT_"*420
FIXED=dict(prompt_tokens=135,prompt_cache_hit_tokens=35,prompt_cache_miss_tokens=100,
           completion_tokens=243,total_tokens=378)


def completion(msg,i=0,reason=None):
    item=dict(index=0,message=msg,finish_reason=reason or ("tool_calls" if msg.get("tool_calls") else "stop"))
    return dict(id=f"d{i}",model=api.MODEL,object="chat.completion",choices=[item],usage=dict(FIXED))


def reply(text,reg):
    choice=json.loads(chat_packet(agent.reply(text,reg,True)["response"]))["choices"][0]
    msg=choice["message"]
    calls=msg.get("tool_calls") or []
    for i,call in enumerate(calls):
        call["id"]=f"native_{reg}_{i}"
    if not calls:
        msg["tool_calls"]=None
    msg["reasoning_content"]=PRIVATE
    return completion(msg,reg)


class Control:
    """Only for measuring an oracle and intentionally wrong input and gate controls."""
    def __init__(self,errors=()):
        self.pos=iter(api.planned())
        self.tasks=iter(run.tasks())
        self.turn=0
        self.calls=0
        self.errors=errors
        self.replays=0

    def __call__(self,raw):
        r=api.decode(raw)
        assert (r["reasoning_effort"],r["model"],r["stream"])==("low","deepseek-flash",False)
        self.calls+=1
        if self.calls<=36:
            start,case=next(self.pos)
            assert raw==api.e.compact(api.decision_body(case)).encode()
            content=api.e.compact(case["expected"]) if self.calls not in self.errors else '{"read":"wrong-file"}'
            resp=completion(dict(role="assistant",content=content,reasoning_content=PRIVATE))
        else:
            assert 1<=r["max_tokens"]<=4096
            if not self.turn:
                self.meta,self.case=next(self.tasks)
                self.actor=FollowOrder(self.case["commit"])
                self.ids={}
            else:
                past=[x for x in r["messages"] if x["role"]=="assistant"]
                if past:
                    assert all(x.get("reasoning_content")==PRIVATE for x in past)
                    assert all(x["tool_call_id"].startswith("native_") for x in r["messages"] if x["role"]=="tool")
                    self.replays+=1
                msg=api.decode(r["messages"][-1]["content"])
                if "records" in msg:
                    msg=msg["records"][-1]
                if msg["status"]=="ok":
                    data=api.decode(msg["output"])
                    if "read_version" in data:
                        self.ids[data["path"]]=data["read_version"]
            text=self.actor.decide(r,self.turn)
            batch=agent.tool_calls(text)
            if self.meta["tools"]=="versions" and batch and batch[0]["name"]=="write_file":
                inputs=[dict(path=p,read_version=self.ids[p]) for p in ("README.md",self.actor.source)]
                text=propose("write_file",dict(**batch[0]["arguments"],depends_on=inputs))
            resp=reply(text,self.turn+1)
            self.turn=self.turn+1 if batch else 0
        return 200,api.e.compact(resp).encode()


class Offline(unittest.TestCase):
    def test_identity(self):
        self.assertEqual((HERE/"inputs.jsonl").read_text(),run.manifest())
        self.assertEqual(len(set(run.manifest().splitlines())),72)
        self.assertEqual(api.LEVELS["workspace"],(468,10))
        self.assertEqual(len(list(api.planned())),36)
        self.assertEqual(len(list(run.tasks())),36)
        for m,c in api.planned():
            request=api.decision_body(c)
            self.assertEqual(request["reasoning_effort"],"low")
            self.assertNotIn("tools",request)
            self.assertFalse(set(("kind","expected","panel","target","index")) & set(request))
        self.assertNotIn("BENCH_MODEL_API_KEY",__import__("os").environ)

    def test_stops(self):
        for err,reason,n in [((8,),"learn_failed",18),((36,),"extra_failed",36)]:
            with tempfile.TemporaryDirectory() as d:
                out=Path(d)/"scores"
                fake=Control(err)
                summary=run.trial(PEER,out,fake)
                self.assertEqual(summary["stop"],reason)
                self.assertEqual(summary["started"],n)
                self.assertEqual(fake.calls,n)
                report=run.audit(out,summary["peer"])
                self.assertFalse(report["qualified"] or report["work"])
                f=out/"learn-07.jsonl"
                records=api.load(f)
                records[-1]["result"]="correct" if n==18 else "wrong_target"
                f.write_text("".join(api.e.compact(r)+"\n" for r in records))
                with self.assertRaises(AssertionError):
                    run.audit(out,summary["peer"])

    def test_peak_and_calls(self):
        msg=completion(dict(role="assistant",content="ok"))
        s=io.StringIO()
        sent=[]
        def send(b):
            sent.append(b)
            return 200,api.e.compact(msg).encode()
        body=api.decision_body(next(api.planned())[1])
        meter=api.Meter(s,send,"workspace")
        expected=35*4+100*200+243*800
        self.assertEqual(meter.max_cost,1_000_000_000)
        meter.units=meter.max_cost-1
        meter.post("test",body)
        self.assertEqual(meter.units,meter.max_cost-1+expected)
        for _ in range(2):
            with self.assertRaises(api.Stop):
                meter.post("test",body)
        self.assertEqual(len(sent),1)
        meter=api.Meter(s,send,"workspace")
        meter.started=467
        meter.post("test",body)
        with self.assertRaises(api.Stop):
            meter.post("test",body)
        self.assertEqual(len(sent),2)
        for bad in [dict(model="different"),dict(reasoning_effort="high"),dict(max_tokens=4097),
                    dict(max_tokens=True),dict(stream=True)]:
            with self.assertRaises(api.Stop):
                api.Meter(s,send,"workspace").post("test",dict(body,**bad))
        self.assertEqual(len(sent),2)

    def test_unconfirmed_not_retried(self):
        def timeout():
            raise TimeoutError("PRIVATE")
        for fn in (timeout,lambda:(401,b"PRIVATE"),lambda:(200,b'{"usage":0,"usage":0}'),
                   lambda:(200,b"null"),lambda:(200,b'{"model":"other","usage":{}}'),
                   lambda:(200,b"_"*(api.runner.LIMIT+1)),
                   lambda:(200,json.dumps(dict(model=api.MODEL,usage=dict(FIXED,prompt_tokens=99))).encode())):
            with tempfile.TemporaryDirectory() as d:
                out=Path(d)/"scores"
                calls=[]
                def send(b):
                    calls.append(1)
                    return fn()
                summary=run.trial(PEER,out,send)
                report=run.audit(out,summary["peer"])
                self.assertEqual((summary["started"],len(calls)),(1,1))
                self.assertEqual(report["groups"]["learn"],{"interrupted":1})
                self.assertNotIn("PRIVATE",(out/"http.jsonl").read_text())

    def test_bad_answer(self):
        for content in ('{}','{"read":"z","read":"x"}','```json\n{"read":"x"}\n```','{"path":"p","content":5}'):
            msg=dict(role="assistant",content=content,reasoning_content=PRIVATE)
            self.assertEqual(api.parse(completion(msg)),{"error":"format"})
            self.assertEqual(api.parse(completion(msg,reason="length")),{"error":"generation_limit"})
        self.assertEqual(api.parse(completion({"role":"assistant","content":"x","refusal":"no"})),{"error":"refusal"})

    def test_native_workspace(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            control=Control()
            with (folder/"http.jsonl").open("x") as log:
                meter=api.Meter(log,control,"workspace")
                self.assertEqual(run.experiment(folder,PEER,meter),"workspace_complete")
            report=run.audit(folder,run.digest(PEER))
            self.assertTrue(report["qualified"])
            self.assertGreater(control.replays,50)
            self.assertEqual(len(report["work"]),36)
            self.assertTrue(all(r["success"] for r in report["work"]))
            self.assertEqual(sum(r["fixed"] for r in report["work"]),16)
            self.assertEqual(sum(r.get("bound_fix",False) for r in report["work"]),8)
            self.assertEqual(report["peak_units"],meter.units)
            self.assertEqual(len(report["events"]),control.calls)
            for file in folder.iterdir():
                text=file.read_text()
                for marker in ("SYNTHETIC_CONTEXT","reasoning_content","cloud.ini","cargo.csv","arguments",
                               "native_","<tool_call>","BEGIN","choices"):
                    self.assertNotIn(marker,text)
            item=folder/"dev-00-existing.jsonl"
            rows=api.load(item)
            rows[1]["checks"][0]["passed"]=False
            item.write_text("".join(api.e.compact(r)+"\n" for r in rows))
            with self.assertRaises(AssertionError):
                run.audit(folder,run.digest(PEER))

    def test_unauthorized_and_limit(self):
        case=next(ws for _,ws in run.tasks())
        for kind in ("outside","limit","bad","no_budget"):
            calls=[]
            def send(data):
                calls.append(1)
                if kind=="limit":
                    packet=reply("Done",1)
                    packet["choices"][0]["finish_reason"]="length"
                elif kind=="bad":
                    packet=reply(read("README.md"),1)
                    packet["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]='{"path":"a","path":"b"}'
                elif kind=="no_budget":
                    packet=reply(read("README.md"),len(calls))
                    packet["usage"]=dict(FIXED,completion_tokens=4096,total_tokens=4231)
                elif len(calls)==1:
                    packet=reply(propose("write_file",dict(path="denied",content="input",overwrite=True)),1)
                else:
                    packet=reply("Done",2)
                return 200,api.e.compact(packet).encode()
            meter=api.Meter(io.StringIO(),send,"workspace")
            row=run.ws.trial(PEER,case,"existing",run.Channel(meter,"test"))
            self.assertTrue(proof116.validate(case,row,"existing"))
            self.assertTrue(row["clean"] and not row["success"])
            if kind=="outside":
                self.assertEqual(row["denied_reviews"],1)
            else:
                self.assertEqual(row["stop"],dict(bad="invalid_response",limit="generation_limit",
                                                  no_budget="generation_budget")[kind])
            self.assertEqual(len(calls),2 if kind in ("outside","no_budget") else 1)


if __name__=="__main__":
    PEER=Path(sys.argv.pop()).resolve()
    unittest.main()
