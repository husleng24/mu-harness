"""Link the same offline decision peer with measured output limits. Unix Makefiles, Linux."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile

base=Path(os.environ["P"])
kit=Path(__file__).resolve().parent
build=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else base/"out/main-build"
dest=Path(sys.argv[2]).resolve() if len(sys.argv)>2 else base/"out/pages"
dest.mkdir(exist_ok=True)
link=shlex.split((build/"CMakeFiles/decision_peer.dir/link.txt").read_text())
flags=(build/"CMakeFiles/mu_tools.dir/flags.make").read_text().splitlines()
opts=shlex.split(next(s.split("=",1)[1] for s in flags if s.startswith("C_FLAGS =")))
def checked(args,here):
    subprocess.run(args,cwd=here,check=True)

with tempfile.TemporaryDirectory(dir=dest) as temp:
    stage=Path(temp)
    src=stage/"src"
    shutil.copytree(base/"main",src)
    checked(["git","apply","--no-index",str(kit/"wider.patch")],src)
    solo=stage/"solo"
    shutil.copytree(src,solo)
    (solo/".offline-copy").touch()
    checked([sys.executable,"-B",str(kit/"one_tool.py"),str(solo)],solo)
    def compile_c(source,out):
        checked([link[0],*opts,"-I"+str(src/"include"),"-I"+str(src/"adapters"),"-I"+str(src/"adapters/tools"),
                 "-isystem",str(src/"third_party/yyjson"),"-c",str(source),"-o",str(stage/(out+".o"))],src)
    def connect(name,parts):
        at=link.index("-o")
        checked(link[:at]+[str(stage/(n+".o")) for n in parts]+["-o",str(dest/name)]+link[at+2:],build)
    compile_c(src/"adapters/tools/jobs.c","jobs")
    compile_c(solo/"app/task.c","task_solo")
    code=(src/"adapters/tools/process.c").read_text()
    spec="First 2048 bytes per stream, possible failure tail."
    before="foreground_tool && !SEGMENTED ? 2048u :"
    assert code.count(before)==1
    for kib in (2,4,8,12,16,"auto","text","group"):
        if kib=="text":
            checked(["git","apply","--no-index",str(kit/"utf8.patch")],src)
            code=(src/"adapters/tools/process.c").read_text()
        if kib=="group":
            checked(["git","apply","--no-index",str(kit/"group.patch")],src)
            compile_c(src/"adapters/tools/jobs.c","jobs")
            code=(src/"adapters/tools/process.c").read_text()
            before="foreground_tool && mu_job_may_expand(process->job) && !SEGMENTED ? 2048u :"
        assert code.count(before)==1
        if kib in ("auto","text","group"):
            # A whole short response can save a round. A longer one gets a compact first look.
            change=code.replace(before,before.replace("2048u","12288u"))
            for stream in ("stdout","stderr"):
                change=change.replace(f"fit_prefix(&{stream}_capture, limit,",
                                      f"fit_prefix(&{stream}_capture, {stream}_capture.size > limit ? MU_PROCESS_CAPTURE_CAP : limit,")
            note="Up to 12 KiB per short stream, else 2 KiB. Shared encoded budget. Possible failure tail."
        else:
            change=code.replace(before,f"foreground_tool && !SEGMENTED ? {1024*kib}u :")
            note=f"At most {kib} KiB per stream. Shared encoded budget. Possible failure tail."
        if kib=="group":
            note+=" At most one expanded result per batch."
        (stage/"process.c").write_text(change)
        compile_c(stage/"process.c","process")
        for tree,label in ((src,"host"),(solo,"only")):
            tools=(tree/"adapters/tools/local_tools.c").read_text()
            assert tools.count(spec)==1
            (stage/"local_tools.c").write_text(tools.replace(spec,note))
            if kib in ("text","group"):
                specfile=stage/"local_tools.c"
                specfile.write_text(specfile.read_text().replace("Escaped bytes use", "Check encoding. Escaped bytes use"))
            compile_c(stage/"local_tools.c","tools")
            connect(f"{label}-{kib}",["process","jobs","tools"]+(["task_solo"] if tree==solo else []))
    # Negative control. Change only the shared hard limit in a fresh private source copy.
    bad=stage/"naive"
    shutil.copytree(base/"main/adapters/tools",bad)
    header=bad/"local_tools.h"
    header.write_text(header.read_text().replace("#define MU_PROCESS_CAPTURE_CAP 2048u","#define MU_PROCESS_CAPTURE_CAP 4096u"))
    compile_c(bad/"process.c","bad")
    compile_c(bad/"jobs.c","bad_jobs")
    connect("naive",["bad","bad_jobs"])
