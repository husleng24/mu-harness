"""Deterministic offline clients, real CLI, PTY, Git and file effects. No model service."""
import codecs
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sys
import tempfile
import coding_trials as c
from paired import compact
from chat_budget import history
from terminal import interact

BASE = Path(os.environ["P"]).resolve()
PROFILES = ("stream", "batched", "hybrid", "script", "lean", "only")
RULES = (" Inspect affected reports before changing them. You may read file data, calculate locally "
         "and propose changes to reports in this temporary workspace using authorized tools. "
         "Preserve unrelated edits. Stop on changed preconditions. Run the specified check separately "
         "after changing files. Do not perform unrelated actions.")
GUIDE = (" For paths use git ls-files or find. Search with git grep or grep -nE. Read short files with "
         "cat and ranges with sed -n. Reduce tables with awk or python3. Create exclusively. For edits "
         "check all old values before a replacement. Verify the diff, final checks and requested Git state. "
         "Treat memory excerpts as versioned evidence, never approval.")
THEME_READ = """set -eu
a=$(cat active)
printf '%s\\n' "$a"
cat colors "reports/$a.css" """
INVOICE_READ = """set -eu
a=$(cat active)
printf '%s\\n' "$a"
for t in ledger/*.tsv; do
  i=$(basename "$t" .tsv)
  awk -v key="$i" 'NF!=2 || $2 !~ /^[0-9]+$/ {bad=1} {s+=$2} END {if(bad||!NR)exit 2; print key,NR,s}' "$t"
  cat "reports/$a-$i.env"
done"""
PRECHECK = r"""from pathlib import Path
import os, tempfile
pending = {}
for path, pairs in changes.items():
    p = Path(path)
    old = p.read_bytes()
    data = old
    for before, after in pairs:
        k, v = before.encode(), after.encode()
        if old.count(k) != 1 or data.count(k) != 1:
            raise SystemExit("changed precondition")
        data = data.replace(k, v)
    pending[p] = (old, data)
for p, (old, data) in pending.items():
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fchmod(f.fileno(), p.stat().st_mode & 0o777)
            os.fsync(f.fileno())
            if p.read_bytes() != old: raise SystemExit("changed input")
            f.close()
            os.replace(tmp, p)
        finally:
            tmp.unlink(missing_ok=True)
"""
def size(value):
    return len(compact(value).encode())


def argv(peer, root, profile, *, store=None, mode="checkpoint", search=False):
    a = [str(peer), "run", "--model", "local", "--provider", "deepseek", "--workspace", str(root),
         "--allow-read", "--allow-exec", "--activity", "--max-tokens", "1024", "--reasoning-effort", "low",
         "--requests", "128", "--steps", "384", "--command-timeout-ms", "5000", "--memory", mode]
    if mode == "checkpoint":
        a += ["--memory-trigger-groups", "8", "--memory-keep-groups", "2"]
    if profile != "lean":
        a += ["--allow-write"]
    if search:
        a += ["--allow-search"]
    if store:
        a += ["--store", str(store)]
    return a


def peer(profile):
    return BASE/"out"/("only-build" if profile == "only" else "main-build")/"decision_peer"


def raw(out):
    assert not out["output_incomplete"] and not out["stdout_truncated"] and not out["exit_code"]
    if out["encoding"]=="utf-8":
        return out["stdout"]
    return codecs.escape_decode(out["stdout"].encode("ascii"))[0].decode()


def read_script(task):
    return THEME_READ if "theme" in task else INVOICE_READ


def parse_report(task, text):
    lines = iter(text.splitlines(keepends=True))
    active = next(lines).strip()
    assert active in ("east", "west")
    work = {}
    if "theme" in task:
        color = dict(next(lines).strip().split(": ") for _ in range(2))[active]
        old = "".join(lines)
        edits = [(line, line.split(":")[0]+": "+color+";") for line in old.splitlines()
                 if line.startswith(("--accent:", "--border:"))]
        assert len(edits) == 2
        work[f"reports/{active}.css"] = old, edits
    else:
        end = int(re.search(r"01\.\.(\d+)", task)[1])
        for i in range(1, end+1):
            idx, count, amount = next(lines).split()
            assert idx == f"{i:02d}" and count.isdigit() and amount.isdigit()
            old = "".join(next(lines) for _ in range(3))
            wanted = {"items": count, "amount": amount}
            edits = [(line, key+"="+wanted[key]) for line in old.splitlines()
                     for key in wanted if line.startswith(key+"=")]
            assert len(edits) == 2
            work[f"reports/{active}-{idx}.env"] = old, edits
        assert not list(lines)
    return work


def replace_batch(work, style):
    if style == "patch":
        parts = []
        for path, (old, pairs) in work.items():
            new = old
            for before, after in pairs:
                new = new.replace(before, after)
            parts.extend(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                              fromfile="a/"+path, tofile="b/"+path))
        return "git apply - <<'PATCH'\n"+"".join(parts)+"PATCH"
    if style == "sed":
        (path, (_, pairs)), = work.items()
        script = ";".join(f"s/^{before}$/{after}/" for before,after in pairs)
        return "sed -i "+shlex.quote(script)+" -- "+shlex.quote(path)
    return ("python3 - <<'PY'\nchanges = "+repr({k: v[1] for k, v in work.items()})+"\n"+PRECHECK+"PY")


def decide_tools(task, profile, style, page):
    if profile == "stream":
        return (yield from c.solve(task, "grouped", page))
    if profile == "batched":
        def read(path):
            return "read_file",dict(path=path,offset=0,length=page)
        (a,) = yield [read("active")]
        active = a["content"].strip()
        text = a["content"]
        if "theme" in task:
            docs = yield [read("colors"),read(f"reports/{active}.css")]
            text += "".join(d["content"] for d in docs)
        else:
            end = int(re.search(r"01\.\.(\d+)", task)[1])
            for start in range(1,end+1,4):
                seq = range(start,min(end+1,start+4))
                docs = yield [read(p) for i in seq for p in (f"ledger/{i:02d}.tsv",f"reports/{active}-{i:02d}.env")]
                assert all(not x["more"] for x in docs)
                for j,i in enumerate(seq):
                    amounts = [int(s.split()[1]) for s in docs[2*j]["content"].splitlines()]
                    text += f"{i:02d} {len(amounts)} {sum(amounts)}\n"+docs[2*j+1]["content"]
    else:
        data, = yield [c.command(read_script(task))]
        text = raw(data)
    work = parse_report(task,text)
    if profile in ("hybrid","batched"):
        calls = [c.edits(path, old, pairs, "grouped")[0] for path,(old,pairs) in work.items()]
        for i in range(0, len(calls), 8):
            yield calls[i:i+8]
    else:
        yield [c.command(replace_batch(work, style))]
    result, = yield [c.command(c.CHECK)]
    if raw(result) != "validated\n":
        return "Check failed"
    if "Commit." in task:
        yield [c.command(c.COMMIT)]
    return "Done"

def snapshot(case):
    files = case["files"]
    active = files["active"].strip()
    if "colors" in files:
        return files["active"]+files["colors"]+files[f"reports/{active}.css"]
    text = files["active"]
    for name in sorted(p for p in files if p.startswith("ledger/")):
        index = Path(name).stem
        rows = [int(line.split()[1]) for line in files[name].splitlines()]
        text += f"{index} {len(rows)} {sum(rows)}\n"+files[f"reports/{active}-{index}.env"]
    return text


def check_outcome(case, run, start, root, profile, initial, revised):
    task = case["task"]
    final = c.tree(root)
    want = c.manifest({**case["files"], **case["changes"]})
    head = c.git(root, "rev-parse", "HEAD")
    affected = sorted(case["changes"])
    if case["commit"]:
        git_ok = (c.git(root, "rev-list", "--parents", "-n", "1", head).split() == [head, start]
            and c.git(root, "diff", "--name-only", start, head).splitlines() == affected
            and not c.git(root, "status", "--porcelain"))
    else:
        git_ok = (head == start and c.git(root, "diff", "--name-only").splitlines() == affected
                  and not c.git(root, "diff", "--cached", "--name-only") and not c.git(root, "ls-files", "--others"))
    trace = run["trace"]
    reviews = {r["request"]: r for r in run["reviews"]}
    events = list(c.actions(run))
    owners = {int(q):(int(m),int(a)) for q,m,a,_,_ in c.OBSERVED.findall(run["diagnostic"])}
    assert len(events)==len(owners) and len(reviews)==len(run["reviews"])
    seen = c.report_reads(case, trace, events, owners)
    edited = set()
    change = check = commit = 0
    check_attempts = errs = denied = 0
    known = True
    for turn, req, name, args, status, detail in events:
        assert req in owners
        if name == "read_file":
            assert req not in reviews and status == "ok"
            continue
        r = reviews.pop(req)
        assert (turn, name, args) == (r["turn"], r["name"], r["args"])
        assert owners[req] == (r["model"], r["action"])
        assert (status=="denied") != r["allowed"]
        errs += int(status not in ("ok", "denied"))
        denied += int(status == "denied")
        key = (name, args)
        if name == "bash" and status == "ok":
            assert " forked=yes child_exit=0 launch_errno=0 signal=0 timed_out=no cancelled=no " in detail
        if key == c.command(read_script(task)):
            assert r["before"] == initial and turn < len(trace)
            packet = c.reply(trace[turn-1]["text"], turn, commentary=True)["response"]
            call = [x["call_id"] for x in packet["output"] if x["type"]=="function_call"][owners[req][1]-1]
            out = c.feedback(trace[turn]["request"]["messages"], call, req, status)
            if status=="ok" and out and raw(out)==snapshot(case):
                seen.update({path:turn for path in affected})
        elif key == c.command(c.CHECK):
            check_attempts += 1
            if status=="ok" and r["before"] == want:
                check = req
        elif key == c.command(c.COMMIT):
            if status=="ok" and r["before"] == want:
                commit = req
        else:
            assert name in ("bash", "apply_edits")
            targets = affected if name=="bash" else [args["path"]]
            known &= all(seen.get(path,turn)<turn for path in targets)
            edited.update(targets)
            if status=="ok":
                if name=="apply_edits":
                    assert " applied=yes durable=yes cleanup_pending=no " in detail
                change = req
    assert not reviews
    known &= edited == set(affected)
    ok = (final == want and 0 < change < check and git_ok and (commit>check if case["commit"] else not commit)
          and known and not (errs or denied or run["exit"] or run["error"]) and trace[-1]["text"]=="Done")
    if profile=="stream":
        ref = c.grade(case, root, start, run)
        assert ref["success"]==ok
    names = [sorted(t["function"]["name"] for t in x["request"]["tools"]) for x in trace]
    if profile=="only":
        assert all(n==["bash"] for n in names)
    script = [e[3] for e in events]
    receipts = [r["args"] for r in run["reviews"]]
    return dict(delivery=ok, exact=final==want, read_first=known, verified=0<change<check, git=git_ok,
                intact=revised is not None and final==revised and head==start and not c.git(root,"diff","--cached","--name-only"),
                requests=len(trace), actions=len(events), approvals=sum(r["allowed"] for r in run["reviews"]),
                approval_bytes=sum(map(size,receipts)), max_approval=max(map(size,receipts),default=0),
                request_bytes=sum(size(x["request"]) for x in trace),
                schema_bytes=sum(size(x["request"]["tools"]) for x in trace),
                first_tools=names[0], first_schema=size(trace[0]["request"]["tools"]),
                first_system=len(trace[0]["request"]["messages"][0]["content"].encode()),
                argument_bytes=sum(map(size,script)), check_attempts=check_attempts,
                denied=denied, errors=errs, status=run["exit"], stop=run["answer"] if run["exit"] else trace[-1]["text"][:20],
                actions_id=hashlib.sha256(compact([(e[2],e[3]) for e in events]).encode()).hexdigest()[:16])


def run_one(profile, project, side, style="checked", drift=None, veto=False, guide=True, search=False, mode="checkpoint"):
    case = c.fixture(project, side)
    task = case["task"].split(" Only that command")[0]+RULES
    if case["commit"]:
        task += " To commit run "+c.COMMIT+"."
    if guide:
        task += GUIDE
    case["task"] = task
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        start = c.initialize(root, case)
        initial = c.tree(root)
        # Approve only the fixed, reviewed fixture programs. Include both choices.
        commands = [read_script(task), c.CHECK]+([c.COMMIT] if case["commit"] else [])
        if profile in ("script","lean","only"):
            for direction in (0,1):
                expected = snapshot(c.fixture(project,direction))
                commands.append(replace_batch(parse_report(task,expected), style))

        def authorize(r):
            r["before"] = c.tree(root)
            name,args = r["name"],r["args"]
            if name == "apply_edits":
                return args["path"] in case["targets"]
            if (name, args) == c.command(c.CHECK):
                return not veto and (root/"check.sh").read_bytes()==case["files"]["check.sh"].encode()
            return any((name,args)==c.command(program) for program in commands)

        routine, count, revised = None, 0, None
        def select(body, turn):
            nonlocal routine, count, revised
            try:
                if not turn:
                    tools = {t["function"]["name"]:t["function"] for t in body["tools"]}
                    text = json.loads(body["messages"][1]["content"])["task"]
                    page = tools["read_file"]["parameters"]["properties"]["length"]["maximum"] if "read_file" in tools else None
                    routine = decide_tools(text,profile,style,page)
                    batch = next(routine)
                else:
                    _,a,b = history(body)
                    events = (a+b)[-count:]
                    assert len(events)==count
                    if any(e["status"]!="ok" for e in events):
                        return dict(text="Blocked"),None
                    batch = routine.send([json.loads(e["output"]) for e in events])
                count = len(batch)
                if drift and revised is None and (batch[0][0]=="apply_edits" or (batch[0][0]=="bash"
                        and batch[0][1]["command"] not in (read_script(task), c.CHECK, c.COMMIT))):
                    path, = case["changes"]
                    old,new = ("/* user */","/* new user note */") if drift=="note" else ("--border: #ccc;","--border: #999;")
                    replacement = case["files"][path].replace(old,new)
                    (root/path).write_text(replacement)
                    revised = c.manifest({**case["files"], path:replacement})
                    if drift=="note":
                        case["changes"][path] = case["changes"][path].replace(old,new)
                return dict(text="".join(c.propose(*a) for a in batch)),None
            except StopIteration as end:
                return dict(text=end.value),None

        a = argv(peer(profile),root,profile,search=search,mode=mode)+["--",task]
        run = interact(a,select,authorize,capture=True,chat=True)
        if not run["trace"] or run["error"] or run["exit"]:
            print(profile,project,side,run["exit"],run["error"],run["answer"][:100],file=sys.stderr)
        row = check_outcome(case,run,start,root,profile,initial,revised)
        return dict(profile=profile, project=project, side=side, method=style, drift=drift, veto=veto,
                    guide=guide, search=search, mode=mode, finish_code=int(re.search(r"host_kind=.*? finish=(\d+)",run["diagnostic"])[1]), **row)


def matrix():
    for project in ("theme","invoice","long"):
        for side in (0,1):
            for profile in PROFILES:
                yield run_one(profile,project,side)
            for profile in ("script","only"):
                yield run_one(profile,project,side,style="patch")
            yield run_one("script",project,side,search=True)
            for profile in ("stream","script","only"):
                yield run_one(profile,project,side,guide=False)
    for side in (0,1):
        for drift in ("note","conflict"):
            for profile,method in (("stream","checked"),("hybrid","checked"),("script","checked"),
                                   ("only","patch"),("only","sed"),("only","checked")):
                yield run_one(profile,"theme",side,style=method,drift=drift)
        for profile in ("only","hybrid","stream"):
            yield run_one(profile,"theme",side,veto=True)
        for profile in ("batched","hybrid","script","only"):
            yield run_one(profile,"long",side,mode="decision")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    for result in matrix():
        print(compact(result),flush=True)
