"""Bounded synthetic checks. No API keys, external service or access to an actual user's store."""
import codecs
import json
from pathlib import Path
import shlex
import subprocess
from tempfile import TemporaryDirectory
from tool_study import BASE,argv,c,compact,history,interact,peer,raw,size

MU = BASE/"out/main-build/mu"
INVENTORY = """for t in git find rg grep sed awk cat head tail jq python3 patch apply_patch mu; do
    if command -v "$t" >/dev/null; then printf '%s\\n' "$t"; fi
done"""
ADDRESS = "src/-主题 notes.txt"
LITERAL = "COLOR=A.B\n"
NESTED = "Keep comments as written.\n"


def run(profile, root, steps, store=None, veto=(), mode="checkpoint", task="Check the approved fixture.",readonly=False):
    seen, tools, approvals, bodies = [],[],[],[]
    def choose(body,t):
        tools.append([x["function"]["name"] for x in body["tools"]])
        if profile == "only":
            assert tools[-1] == ["bash"]
        bodies.append(body)
        if t:
            _,original,current=history(body)
            obs=(original+current)[-1]
            try:
                data=json.loads(obs["output"])
            except ValueError:
                data=obs["output"]
            seen.append((obs["status"],data))
        if t>=len(steps):
            return dict(text="Done"),None
        step=steps[t]
        if callable(step):
            step=step(seen,tools[-1],body)
        if isinstance(step,str):
            step=c.command(step)
        assert step[0] in tools[-1]
        approvals.append(step)
        return dict(text=c.propose(*step)),None
    def authorize(r):
        step=approvals[r["turn"]-1]
        assert (r["name"],r["args"])==step
        return r["turn"] not in veto
    a=argv(peer(profile),root,profile,store=store,mode=mode,search=readonly)
    if readonly:
        a=[s for s in a if s not in ("--allow-write","--allow-exec","--command-timeout-ms","5000")]
    out=interact(a+["--",task],choose,authorize,capture=True,chat=True)
    assert not out["exit"] and not out["error"] and len(seen)==len(steps), (out["answer"],out["diagnostic"][-290:])
    return seen, tools, len(out["reviews"]), bodies


def samples():
    with TemporaryDirectory() as td:
        root=Path(td)
        c.initialize(root,{"files":{ADDRESS:LITERAL,"src/AGENTS.md":NESTED,"src/distinct.txt":"COLOR=AxB\n"}})
        (root/"src/local.txt").write_text("COLOR=local\n")
        args=("read_file",dict(path=ADDRESS,offset=0,length=4096))
        seen, tools, approvals,_ = run("script",root,[args],readonly=True)
        observed=seen[0][1]
        assert observed["content"]==LITERAL
        assert observed["directory_rules"]==[dict(source="src/AGENTS.md",content=NESTED)]
        assert "bash" not in tools[0] and approvals==0
        print(compact(dict(probe="read_only",tools=tools[0],received_nested_rules=True,approvals=approvals)))
        cmds=[INVENTORY, "git ls-files -z -- src", "find ./src -type f -print0",
              "git grep -nF -- 'A.B' -- src", "grep -HnE -- '^COLOR=A.B$' src/*.txt",
              "cat -- "+shlex.quote(ADDRESS),"cat -- src/AGENTS.md",
              "grep -nF -- not_present src/distinct.txt","grep -nF -- not_present src/missing.txt"]
        seen,_,approvals,_=run("only",root,cmds)
        names=raw(seen[0][1]).splitlines()
        listed=set(raw(seen[1][1]).rstrip("\0").split("\0"))
        found=set(raw(seen[2][1]).rstrip("\0").split("\0"))
        assert ADDRESS in listed and "src/local.txt" not in listed
        assert "./"+ADDRESS in found and "./src/local.txt" in found
        assert raw(seen[3][1]).count("COLOR=")==1 and raw(seen[4][1]).count("COLOR=")==2
        assert raw(seen[5][1])==LITERAL and "directory_rules" not in seen[5][1]
        assert raw(seen[6][1])==NESTED
        statuses=[s[1]["exit_code"] for s in seen[-2:]]
        assert statuses==[1,2]
        print(compact(dict(probe="shell_discovery",available=names,tracked_count=len(listed),tree_count=len(found),
              literal_hits=1,regex_hits=2,miss_and_error=statuses,received_nested_rules=False,explicit_rules_read=True)))
        cmds=["set -C; printf '%s\\n' first > 'src/-new note.txt'",
              "set -C; printf '%s\\n' second > 'src/-new note.txt'",
              "cat -- 'src/-new note.txt'"]
        seen,_,reviews,_=run("only",root,cmds)
        assert [s[0] for s in seen]==["ok","error","ok"] and raw(seen[2][1])=="first\n"
        assert (root/"src/-new note.txt").read_bytes()==b"first\n"
        print(compact(dict(probe="exclusive_create",outcomes=[s[0] for s in seen],unchanged=True,approvals=reviews)))
        # Compare the original tool binding to a shell-only read after the file vanishes.
        for profile in ("script","only"):
            p=root/"log.txt"
            p.write_text("A"*4096+"LAST\n")
            def after(seen,tools,body):
                p.unlink()
                data=seen[0][1]
                assert data["stdout_truncated"] and data["stdout"]=="A"*2048
                if "read_job" in tools:
                    return "read_job",dict(job=data["log_job"],stream="stdout",offset=4096,limit=4)
                return "tail -c 5 log.txt"
            seen,tools,_,_=run(profile,root,["cat log.txt",after])
            got=seen[1][0]=="ok" and seen[1][1].get("escaped_bytes")=="LAST"
            assert got==(profile=="script")
            print(compact(dict(probe="vanished_source",profile=profile,captured=len(seen[0][1]["stdout"]),
                               handle_returned=bool(seen[0][1].get("log_job")),can_page="read_job" in tools[1],retrieved_tail=got)))

def memory():
    with TemporaryDirectory() as td:
        p=Path(td)
        root=p/"project"
        root.mkdir()
        ledger=p/"ledger"
        ledger.mkdir(mode=0o700)
        choice=root/"chosen.txt"
        choice.write_text("Accent amber\n")
        def swap(observations,tools,body):
            assert raw(observations[-1][1])=="Accent amber\n"
            choice.write_text("Accent blue\n")
            return "cat chosen.txt"
        seen,_,reviews,_=run("only",root,["cat chosen.txt",swap,"printf 'Accent fake\\n'"],store=ledger,
                             veto={3},task="Look up Accent, distinguishing old and current observations.")
        assert seen[2][0]=="denied" and raw(seen[1][1])=="Accent blue\n"
        # Read only after the original owner closes the store. The exported data is synthetic.
        def call(*args):
            return subprocess.check_output([MU,"memory",*args],text=True)
        data=call("export",ledger)
        rows=[json.loads(s) for s in data.splitlines()]
        old,new=[r for r in rows if r["kind"]=="observation" and r["status"]=="ok"]
        assert json.loads(call("artifact",ledger,str(old["run"]),str(old["record"])))==old
        assert json.loads(call("artifact",ledger,str(new["run"]),str(new["record"])))==new
        assert raw(json.loads(old["body"]))=="Accent amber\n"
        assert raw(json.loads(new["body"]))=="Accent blue\n"
        by_text=[r["kind"] for r in rows if "Accent" in compact(r)]
        assert len(by_text)>2 and "proposal" in by_text and by_text.count("observation")==2
        review=p/"review"
        review.mkdir()
        (review/"history.jsonl").write_text(data)
        command="""jq -c 'select(.kind=="observation" and .stream==0 and .published==1 and .status=="ok") |
          . as $r | (.body|fromjson) | select(.exit_code==0 and .output_incomplete==false and .stdout_truncated==false) |
          [$r.run, $r.record, .stdout]' history.jsonl"""
        seen,_,_,_=run("only",review,["grep -cF Accent history.jsonl",command])
        matches=int(raw(seen[0][1]))
        actual=[json.loads(line) for line in raw(seen[1][1]).splitlines()]
        assert matches==len(by_text) and actual==[[1,3,"Accent amber\n"],[1,6,"Accent blue\n"]]
        print(compact(dict(probe="text_history",matched=matches,kinds=by_text,verified_records=actual,
                           obtained_exact_artifacts=True,unexecuted_proposal_excluded=True)))
        # The CLI for active knowledge is available via an explicit build path.
        store=p/"knowledge"
        store.mkdir(mode=0o700)
        call("enable",store,root)
        call("remember",store,root,"accent","v1","0","0","--","Accent amber")
        call("remember",store,root,"purpose","v1","1","0","--","Preserve user notes")
        def current():
            return [json.loads(s) for s in call("keys",store,root).splitlines()]
        rev=current()[0]["revision"]
        prefix=[str(MU),"memory"]
        call("remember",store,root,"accent","v2",str(rev),"0","--","Accent blue")
        stale=subprocess.run(prefix+["remember",str(store),str(root),"accent","v2",str(rev),"0","--","Accent cyan"],
                             capture_output=True,text=True)
        assert stale.returncode and "revision conflict" in stale.stderr
        assert current()[0]["revision"]==rev+1
        assert json.loads(call("find",store,root,"v1","user notes"))["text"]=="Preserve user notes"
        assert call("find",store,root,"v1","Accent")==""
        now=json.loads(call("find",store,root,"v2","Accent"))
        assert now["text"]=="Accent blue" and not now["verified"]
        # Only fixed commands in a synthetic, closed store are authorized here.
        search=shlex.join([*prefix,"find",str(store),str(root),"v2","Accent"])
        seen,_,reviews,_=run("only",root,[search])
        assert json.loads(raw(seen[0][1]))==now
        params=["--recall",str(store),"accent","v2","--","What is the preference?"]
        a=argv(peer("only"),root,"only")
        noexec=[x for x in a if x not in ("--command-timeout-ms","5000","--allow-exec","--allow-write")]
        rejected=subprocess.run(a+params,capture_output=True,text=True)
        assert rejected.returncode and "request " not in rejected.stdout
        allowed=interact([str(peer("script"))]+noexec[1:]+params,
                         lambda body,t:(dict(text="Done"),None),lambda r:False,capture=True,chat=True)
        assert not allowed["exit"] and "Accent blue" in compact(allowed["trace"][0]["request"]["messages"])
        assert "bash" not in [s["function"]["name"] for s in allowed["trace"][0]["request"]["tools"]]
        print(compact(dict(probe="knowledge",key=now["key"],accepted="v2",version_filtered=True,
                           content_verified=now["verified"],stale_write_rejected=True,other_key_intact=True,
                           explicit_cli_found_via_shell=True,recall_read_only=True,recall_and_exec_rejected=True)))

def projections():
    # This is a fixture-side export after publication. The product has no automatic text mirror.
    for arm in ("live_lookup","shell_only","shell_view","modified_view"):
        profile = "script" if arm=="live_lookup" else "only"
        with TemporaryDirectory() as td:
            root=Path(td)
            source=root/"input"
            original="x"*900+" AMBER_547\n"
            source.write_text(original)
            def move(seen,tools,body):
                assert seen[0][0]=="ok" and raw(seen[0][1])==original
                source.unlink()
                return "printf moved"
            def recall(seen,tools,body):
                assert "AMBER_547" not in compact(body)
                projection = history(body)[0][0]
                entry = json.loads(projection["derived_summary"])["events"][0]
                assert entry["tool"]=="bash" and entry["status"]=="ok" and entry["record"]==3
                revision, record=projection["source_revision"],entry["record"]
                if arm=="live_lookup":
                    return "read_evidence",dict(record=record,source_revision=revision)
                if arm=="shell_only":
                    return "cat input"
                # This example uses a disposable workspace. Real access and immutability require a separate owner.
                path=f"view/{revision}/{record}.stdout"
                (root/path).parent.mkdir(parents=True)
                (root/path).write_text(raw(seen[0][1]))
                if arm=="modified_view":
                    (root/path).write_text("x"*900+" BLUE_548\n")
                return f"cat -- {path}"
            seen,_,reviews,_=run(profile,root,["cat input",move,"printf a","printf b",recall],
                                  mode="decision",task="Recover the selector from the first published observation.")
            matched=seen[-1][0]=="ok" and raw(seen[-1][1])==original
            assert matched==(arm in ("live_lookup","shell_view"))
            print(compact(dict(probe="live_history",arm=arm,missing_raw_before_query=True,exact_original=matched,
                               final_status=seen[-1][0],approvals=reviews)))
    for arm in ("native","redirect","checked"):
        with TemporaryDirectory() as td:
            root=Path(td)
            path=root/"input"
            path.write_text("old\n")
            def change(seen,tools,body):
                path.write_text("user\n")
                if arm=="native":
                    return "write_file",dict(path="input",content="new\n",overwrite=True)
                if arm=="redirect":
                    return "printf 'new\\n' > input"
                return "printf 'old\\n' | cmp -s - input && printf 'new\\n' > input"
            steps = [("read_file",dict(path="input",offset=0,length=100)) if arm=="native" else "cat input",change]
            seen,_,reviews,_=run("script" if arm=="native" else "only",root,steps)
            kept=path.read_bytes()==b"user\n"
            assert kept==(arm!="redirect")
            print(compact(dict(probe="stale_overwrite",arm=arm,user_edit_kept=kept,status=seen[-1][0],approvals=reviews)))



def reads():
    with TemporaryDirectory() as td:
        root=Path(td)
        value="start\n"+("line\n"*1800)+"FLAG=violet\n"
        (root/"data").write_text(value)
        result,_,approved,bodies=run("script",root,[("read_file",dict(path="data",offset=0,length=24576))],readonly=True)
        assert result[0][1]["content"]==value and approved==0
        print(compact(dict(probe="whole_file",arm="read_file",bytes=len(value),actions=1,approvals=approved,
                           request_bytes=sum(map(size,bodies)),requests=len(bodies))))
        commands=[f"dd if=data bs=2048 skip={i} count=1 status=none" for i in range((len(value)+2047)//2048)]
        result,_,approved,bodies=run("only",root,commands)
        assert "".join(raw(x[1]) for x in result)==value
        print(compact(dict(probe="whole_file",arm="dd",bytes=len(value),actions=len(commands),approvals=approved,
                           request_bytes=sum(map(size,bodies)),requests=len(bodies))))
        args=("search_text",dict(directory=".",query="FLAG=",file_pattern="data"))
        result,_,approved,bodies=run("script",root,[args],readonly=True)
        m,=result[0][1]["matches"]
        assert result[0][1]["complete"] and m["line"]==1802 and m["snippet"]=="FLAG=violet"
        print(compact(dict(probe="one_line",arm="search_text",returned=str(m["line"])+":"+m["snippet"],actions=1,
                           approvals=approved,request_bytes=sum(map(size,bodies)),requests=len(bodies))))
        result,_,approved,bodies=run("only",root,["grep -n '^FLAG=' data"])
        assert raw(result[0][1])=="1802:FLAG=violet\n"
        print(compact(dict(probe="one_line",arm="grep",returned=raw(result[0][1]).strip(),actions=1,approvals=approved,
                           request_bytes=sum(map(size,bodies)),requests=len(bodies))))

if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    samples()
    memory()
    projections()
    reads()
