"""Deterministic control cases. No credentials, no network, no saved reply text."""
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import run125 as run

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
import meter125 as api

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
    """Drive the same raw transport from public observations. No hidden answer is passed."""
    def __init__(self):
        self.tasks=iter(run.tasks())
        self.calls=self.turn=self.replays=0
        self.starts={}

    def __call__(self,raw):
        r=api.decode(raw)
        assert (r["reasoning_effort"],r["model"],r["stream"])==("low","deepseek-flash",False)
        assert 1<=r["max_tokens"]<=4096
        self.calls+=1
        if not self.turn:
            self.meta,self.case=next(self.tasks)
            self.actor=FollowOrder(self.case["commit"])
            assert api.e.sha(raw.decode())==self.meta["first"]
            self.starts[self.meta["slot"]]=r
        else:
            past=[x for x in r["messages"] if x["role"]=="assistant"]
            if past:
                assert all(x.get("reasoning_content")==PRIVATE for x in past)
                assert all(x["tool_call_id"].startswith("native_") for x in r["messages"] if x["role"]=="tool")
                self.replays+=1
        text=self.actor.decide(r,self.turn)
        batch=agent.tool_calls(text)
        resp=reply(text,self.turn+1)
        self.turn=self.turn+1 if batch else 0
        return 200,api.e.compact(resp).encode()


class Offline(unittest.TestCase):
    def test_identity_and_order(self):
        self.assertEqual((HERE/"inputs.jsonl").read_text(),run.manifest())
        self.assertEqual(len(set(run.manifest().splitlines())),16)
        self.assertEqual((api.MAX_CALLS,api.MAX_UNITS),(192,950483024))
        rows=list(run.tasks())
        self.assertEqual([x[0]["policy"] for x in rows[::2]],["hidden","visible"]*2+["visible","hidden"]*2)
        for (a,p),(b,q) in zip(rows[::2],rows[1::2]):
            self.assertEqual(a["base"],b["base"])
            self.assertNotEqual(a["first"],b["first"])
            self.assertEqual(dict(p,task=q["task"]),q)
            self.assertEqual(p["commit"],True)
        for i in range(0,len(rows),4):
            x,y=rows[i][1],rows[i+2][1]
            self.assertNotEqual(x["target"],y["target"])
            self.assertEqual([x["source"]],[f for f in x["files"] if x["files"][f]!=y["files"][f]])

    def test_guard_and_diagnostics(self):
        for item in list(run.tasks())[:2]:
            meta,case=item
            calls=[]
            def send(data):
                calls.append(data)
                text=propose("run_process",dict(argv=["git","status","-s"],cwd=".")) if len(calls)==1 else "Blocked"
                return 200,api.e.compact(reply(text,len(calls))).encode()
            meter=api.Meter(io.StringIO(),send)
            row=run.ws.trial(PEER,case,run.Channel(meter,meta,case["task"]))
            run.validate(case,row)
            self.assertEqual(row["commands"],[dict(request=2,approved=False,family="git",policy="arguments")])
            self.assertFalse(row["success"])
            wrong=dict(meta,first="0"*64)
            with self.assertRaises(api.Stop):
                run.ws.trial(PEER,case,run.Channel(meter,wrong,case["task"]))
            self.assertEqual(len(calls),2)

    def test_peak_and_calls(self):
        msg=completion(dict(role="assistant",content="ok"))
        s=io.StringIO()
        sent=[]
        def send(b):
            sent.append(b)
            return 200,api.e.compact(msg).encode()
        body=dict(model=api.MODEL,max_tokens=api.LIMIT,reasoning_effort="low",stream=False)
        meter=api.Meter(s,send)
        expected=35*4+100*200+243*800
        self.assertEqual(meter.max_cost,950_483_024)
        meter.units=meter.max_cost-1
        meter.post("test",body)
        self.assertEqual(meter.units,meter.max_cost-1+expected)
        for _ in range(2):
            with self.assertRaises(api.Stop):
                meter.post("test",body)
        self.assertEqual(len(sent),1)
        meter=api.Meter(s,send)
        meter.started=191
        meter.post("test",body)
        with self.assertRaises(api.Stop):
            meter.post("test",body)
        self.assertEqual(len(sent),2)
        for bad in [dict(model="different"),dict(reasoning_effort="high"),dict(max_tokens=4097),
                    dict(max_tokens=True),dict(stream=True)]:
            with self.assertRaises(api.Stop):
                api.Meter(s,send).post("test",dict(body,**bad))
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
                self.assertTrue(report["work"][0]["interrupted"])
                self.assertNotIn("PRIVATE",(out/"http.jsonl").read_text())

    def test_native_workspace(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            control=Control()
            with (folder/"http.jsonl").open("x") as log:
                meter=api.Meter(log,control)
                self.assertEqual(run.experiment(folder,PEER,meter),"workspace_complete")
            report=run.audit(folder,run.digest(PEER))
            for i in range(8):
                x,y=(control.starts[f"dev-{i:02}-{k}"] for k in run.POLICIES)
                a,b=(api.decode(q["messages"][1]["content"]) for q in (x,y))
                self.assertEqual(dict(b,task=a["task"]),a)
                self.assertIn("git status --short",b["task"])
                self.assertNotIn("git status --short",a["task"])
                y["messages"][1]["content"]=x["messages"][1]["content"]
                self.assertEqual(x,y)
            self.assertGreater(control.replays,50)
            self.assertEqual(len(report["work"]),16)
            self.assertTrue(all(r["success"] for r in report["work"]))
            self.assertEqual(sum(r["fixed"] for r in report["work"]),16)
            self.assertTrue(all(r["verified_before_commit"] for r in report["work"]))
            self.assertEqual(report["peak_units"],meter.units)
            self.assertEqual(len(report["events"]),control.calls)
            for file in folder.iterdir():
                text=file.read_text()
                for marker in ("SYNTHETIC_CONTEXT","reasoning_content","loft.ini","pack.csv","fade.plan","seconds=",
                               "native_","<tool_call>","BEGIN","choices"):
                    self.assertNotIn(marker,text)
            item=folder/"dev-00-hidden.jsonl"
            rows=api.load(item)
            rows[1]["checks"][0]["passed"]=False
            item.write_text("".join(api.e.compact(r)+"\n" for r in rows))
            with self.assertRaises(AssertionError):
                run.audit(folder,run.digest(PEER))

    def test_unauthorized_and_limit(self):
        meta,case=next(run.tasks())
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
            meter=api.Meter(io.StringIO(),send)
            row=run.ws.trial(PEER,case,run.Channel(meter,meta,case["task"]))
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
