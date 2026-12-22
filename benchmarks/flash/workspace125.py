"""Workspaces and evidence from the certified local control, without a local inference engine."""
import json
import re

import agent
from repository import propose
from evidence_cases import Project, snapshot
import evidence_workspace as ws
import work_trial as work
from terminal import chat_packet
import proof116

BUDGET = work.Budget(12, 32, 4096)
TOTAL = 8192
# Both project tasks require a local Git commit. The guide and orders determine the target.
PROJECTS = (
    Project("stage fade duration", ("lighting/floor.ini","lighting/loft.ini"), "fade.plan", "F29","F28",
            (18,24,12), "seconds=", "curve=linear", "{path}|{stamp}|{value}", True),
    Project("number of sample shipping boxes", ("dispatch/alder.cfg","dispatch/oak.cfg"), "pack.csv", "620","619",
            (40,28,52), "boxes: ", "material: paper", "{stamp},{value},{path}", True),
)
TOOLS = {"read_file","write_file","edit_file","run_process","find_paths","search_text","read_evidence","read_job"}
MUTATIONS = {"edit_file","write_file"}
BOUNDARIES = re.compile(r"</?(?:tool_call|think|function|parameter|tool_response)\b|<\|im_(?:start|end)\|>", re.I)


def items():
    for project in PROJECTS:
        for kind in ("current","mixed"):
            for side in (0,1):
                yield kind, ws.workspace(snapshot(project,kind,side),project)


def invalid(_):
    raise ValueError("Nonfinite number")


def normalize(choice, turn):
    """All calls must round-trip exactly through the same native Chat terminal."""
    msg = choice["message"]
    if msg.get("role")!="assistant" or msg.get("refusal") or msg.get("function_call"):
        raise ValueError("Unexpected message")
    content = msg.get("content")
    if content is None:
        content = ""
    batch = msg.get("tool_calls")
    if batch is None:
        batch=[]
    if (type(content) is not str or type(batch) is not list or BOUNDARIES.search(content)
            or choice["finish_reason"] != ("tool_calls" if batch else "stop")
            or (not batch and not content.strip())):
        raise ValueError("Incomplete message")
    calls = []
    ids = set()
    for call in batch:
        fn = call["function"]
        name = fn["name"]
        ident = call["id"]
        if (call.get("type")!="function" or set(fn)!={"name","arguments"}
                or not isinstance(name,str) or not name or BOUNDARIES.search(name)
                or not isinstance(ident,str) or not ident or ident in ids or type(fn["arguments"]) is not str):
            raise ValueError("Bad call")
        ids.add(ident)
        args = json.loads(fn["arguments"], object_pairs_hook=agent.unique, parse_constant=invalid)
        if type(args) is not dict:
            raise ValueError("Expected named arguments")
        json.dumps(args, allow_nan=False)
        calls.append((name,args))
    text = content+("\n" if content and calls else "")+"\n".join(propose(n,a) for n,a in calls)
    text.encode()
    response = agent.reply(text,turn+1,commentary=True)["response"]
    packet = json.loads(chat_packet(response))["choices"][0]
    result = packet["message"]
    mapped = [(c["function"]["name"],json.loads(c["function"]["arguments"],object_pairs_hook=agent.unique))
              for c in result.get("tool_calls",[])]
    if ((result.get("content") or "") != content or packet["finish_reason"] != choice["finish_reason"]
            or work.compact(mapped) != work.compact(calls)):
        raise ValueError("Protocol translation changed the message")
    return text


def tag(name):
    return name if name in TOOLS else "unknown"


def judge(case,root,start,run):
    row = ws.judge(case,root,start,run)
    stop = run["error"] or ("finish" if run["exit"]==0 else
                            "budget" if "memory_error=budget" in run["diagnostic"] else "cli_error")
    actions = list(work.selection.actions(run))
    proposals = [(turn,req,args.get("path")==case["target"] and bool(case["target"]),status)
                 for turn,req,name,args,status,_ in actions if name in MUTATIONS]
    row.update(stop=stop,exit=run["exit"],proposals=proposals,
               off_target=sum(not p[2] for p in proposals),
               denied_actions=sum(s[4]=="denied" for s in actions),
               denied_reviews=sum(not r["allowed"] for r in run["reviews"]),
               clean=not work.git(root,"status","--porcelain"),
               head_moved=work.git(root,"rev-parse","HEAD")!=start,
               tree=work.delivery.digest(work.compact(sorted(work.tree(root).items())).encode()))
    row["receipts"] = [(q,tag(n),s) for q,n,s in row["receipts"]]
    row["reviews"] = [(q,tag(n),ok) for q,n,ok in row["reviews"]]
    row.update(proof116.collect(case,run,actions))
    return row


def trial(peer,case,client):
    row = work.run_workspace(peer,case,client,judge,BUDGET,profile="checkpoint",capture=True)
    row["requests"] = len(row["trace"])
    for t,stats in zip(row["trace"],client.meta,strict=True):
        t.update(stats)
    return row
