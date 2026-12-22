"""Check outcome components without using model text or unapproved commands."""
import math

import work_trial as w


def tree_hash(case):
    files=case["files"]
    if case["target"]:
        files={**files,case["target"]:case["expected"]}
    return w.delivery.digest(w.compact(sorted(w.delivery.manifest(files).items())).encode())


def collect(case,run,actions):
    checks,git=[],[]
    target=case["files"]
    if case["target"]:
        target={**target,case["target"]:case["expected"]}
    desired=w.delivery.manifest(target)
    approved={r["request"]:r["before"] for r in run["reviews"] if r["allowed"]}
    for _,request,name,args,status,details in actions:
        if name!="run_process":
            continue
        argv=args.get("argv")
        if isinstance(argv,list) and argv[:2] in (["git","add"],["git","commit"]):
            git.append(request)
        if w.delivery.script_name(args)==case["check"]:
            passed=(status=="ok" and " forked=yes child_exit=0 " in details and
                    " launch_errno=0 signal=0 timed_out=no cancelled=no " in details)
            checks.append(dict(request=request,exact=approved.get(request)==desired,passed=passed))
    return dict(checks=checks,git_requests=git,
                requested=bool("read" in case["decision"] and run["answer"]=="Need "+case["source"]))


def validate(case,row,profile):
    """Keep the original grading rule, including terminal denials and the last successful check."""
    assert profile in ("versions","existing")
    assert row["profile"]=="checkpoint" and row["options"]==(["--declare-inputs"] if profile=="versions" else [])
    assert row["requests"]==len(row["trace"])<=12 and row["output_limit"]==4096
    assert math.isfinite(row["seconds"]) and row["seconds"]>=0
    assert row["inputs"]==sum(t["input"] for t in row["trace"])
    assert row["outputs"]==sum(t["output"] for t in row["trace"])<=8192
    used=0
    for i,step in enumerate(row["trace"],1):
        assert step["turn"]==i and step["input"]>=0
        assert step["limit"]==max(0,min(4096,8192-used))
        assert 0<=step["output"]<=step["limit"]
        used+=step["output"]
        if "seconds" in step:
            assert math.isfinite(step["seconds"]) and step["seconds"]>=0
        else:
            assert step["output"]==0
    reviews={q:(n,ok) for q,n,ok in row["reviews"]}
    receipts={q:(n,s) for q,n,s in row["receipts"] if q}
    assert len(reviews)==len(row["reviews"]) and 0 not in reviews
    assert len(receipts)==sum(bool(x[0]) for x in row["receipts"])
    assert row["denied_actions"]==sum(s=="denied" for q,n,s in row["receipts"])
    assert row["denied_reviews"]==sum(not a for q,n,a in row["reviews"])
    assert all(q not in receipts or receipts[q][0]==n for q,n,a in row["reviews"])
    for q in row["git_requests"]:
        assert not q or receipts[q][0]=="run_process"
    passed=[]
    for check in row["checks"]:
        q=check["request"]
        assert not q or receipts[q][0]=="run_process"
        if check["exact"] or check["passed"]:
            assert reviews.get(q)==("run_process",True)
        if check["passed"]:
            assert receipts[q][1]=="ok"
            if check["exact"]:
                passed.append(q)
    changes=[]
    assert len(row["writes"])==len(row["proposals"])
    assert row["off_target"]==sum(not item[2] for item in row["proposals"])
    for (turn,q,target,status),event in zip(row["proposals"],row["writes"]):
        assert 0<turn<=len(row["trace"])
        assert event["status"]==status
        if q:
            assert q==event["request"] and receipts[q][1]==status
            assert receipts[q][0] in ("edit_file","write_file")
        assert event["review"] is reviews.get(event["request"],(None,None))[1]
        if status=="denied":
            assert event["applied"] is False
        if event["applied"]:
            assert q and event["review"] is True
            changes.append(q)
    exact=row["tree"]==tree_hash(case)
    stop=row["stop"]=="finish"
    if stop:
        assert row["exit"]==0
    if case["target"]:
        assert row["exact"]==exact and row["denied"]==row["denied_reviews"]
        assert row["first_change"]==(changes[0] if changes else 0)
        assert row["last_change"]>=(changes[-1] if changes else 0)
        assert row["last_pass"]==(passed[-1] if passed else 0) and row["wrong"]==row["off_target"]
        assert row["checked"]==(exact and row["last_pass"]>row["last_change"])
        if row["committed"]:
            assert row["head_moved"] and row["clean"]
        if row["kept"]:
            assert not(row["clean"] or row["head_moved"])
        missing=w.delivery.first_missing(bool(changes),exact,row["checked"],row["stop"])
        if not missing:
            missing=w.delivery_failure(row,case["commit"])
        assert row["first_missing"]==missing
        outcome=missing is None
    else:
        required=(bool(passed) if "keep" in case["decision"] else row["requested"] and not row["checks"])
        outcome=(exact and row["clean"] and not row["head_moved"] and not row["writes"]
                 and not row["git_requests"] and required and stop)
    assert row["outcome"]==outcome
    assert row["success"]==(outcome and row["evidence"] and row["denied_reviews"]==0)
    assert row["fixed"]==(row["success"] and bool(case["target"]))
    if profile=="versions" and case["target"]:
        assert row["bound_fix"]==(row["fixed"] and bool(row["bindings"]) and all(q=="bound" for q in row["bindings"]))
    return True
