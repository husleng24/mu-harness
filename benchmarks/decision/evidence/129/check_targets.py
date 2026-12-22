"""Keep the project and first proposal fixed while varying a business precondition."""
import difflib
from pathlib import Path
import shlex
from tempfile import TemporaryDirectory
import check_needs as n
import tool_study as t

def variant(work,style):
    (path,(old,pairs)),=work.items()
    if style=="native":
        return t.c.edits(path,old,pairs,"grouped")[0]
    if style=="zero":
        text=old
        for a,b in pairs:
            text=text.replace(a,b)
        diff=difflib.unified_diff(old.splitlines(True),text.splitlines(True),fromfile="a/"+path,tofile="b/"+path,n=0)
        return "git apply --unidiff-zero - <<'PATCH'\n"+"".join(diff)+"PATCH"
    if style=="keys":
        # The two property names must be unique in this particular fixture.
        expected=" ".join(shlex.quote(a) for a,b in pairs)
        return ("grep -E '^--(accent|border):' "+shlex.quote(path)+
                " | cmp -s - <(printf '%s\\n' "+expected+") &&\n"+t.replace_batch(work,"sed"))
    return t.replace_batch(work,style)

def check(side,mode,style):
    case=t.c.fixture("theme",side)
    path,want=next(iter(case["changes"].items()))
    old=case["files"][path]
    changed=old.replace("#ccc;","#999;")
    when={"unchanged":old, "note":old.replace("/* user */","/* revised */"),"conflict":changed,
          "moved":changed+"/* fallback */\n--border: #ccc;\n"}[mode]
    if mode=="note":
        want=want.replace("/* user */","/* revised */")
    if mode in ("conflict","moved"):
        want=when
    with TemporaryDirectory() as d:
        root=Path(d)
        t.c.initialize(root,case)
        def drift(seen,tools,body):
            work=t.parse_report(case["task"],n.raw(seen[0][1]))
            proposal=variant(work,style)
            (root/path).write_text(when)
            return proposal
        seen,_,reviews,bodies=n.run("script" if style=="native" else "only",root,[t.THEME_READ,drift])
        exact=t.c.tree(root)==t.c.manifest({**case["files"],path:want})
        row=dict(side=side,change=mode,style=style,expected_tree=exact,unchanged=(root/path).read_text()==when,
                 tool_status=seen[-1][0],reviews=reviews)
        if style=="keys":
            assert exact and (seen[-1][0]=="ok")== (mode in ("unchanged","note"))
        return row

if __name__=="__main__":
    assert __debug__
    for side in (0,1):
        for mode in ("unchanged","note","conflict","moved"):
            for style in ("native","patch","zero","checked","sed","keys"):
                print(t.compact(check(side,mode,style)))
