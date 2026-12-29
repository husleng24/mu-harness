"""Run the requested check entirely inside the disposable boot."""

import os
from pathlib import Path


if not Path("/proc/1/comm").exists() or not Path("/suite").is_file():
    raise SystemExit("Requires the dedicated test guest")
Path("/sys/fs/cgroup/suite/cgroup.procs").write_text(str(os.getpid()))
if not Path("/privileged").exists():
    os.setgroups([])
    os.setgid(1000)
    os.setuid(1000)
    os.environ["HOME"] = "/tmp/home"
    os.execv("/usr/bin/setpriv", ["setpriv", "--nnp", "/job"])
os.execv("/job", ["/job"])
