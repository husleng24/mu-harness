#!/usr/bin/python3 -IB
"""Trusted /job for the offline disposable Linux validation image."""
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import time

if __file__ != "/job" or not Path("/privileged").is_file() or os.getuid() != 0:
    raise SystemExit("Requires dedicated guest")
runpy.run_path("/src/app/runtime/boot.py")["prepare"]()
tasks = ["none", "budget", "cancel", "crash", "read", "repair", "fixed", "mixed", "refuse", "drift"]
if Path("/baseline").is_dir():
    tasks += ["clean", "build"]
deployment = Path("/controller")
deployment.mkdir()
for source, name in [("app/runtime/client.py", "client.py"), ("tests/restricted/build.sh", "build.sh"),
                     ("tests/restricted/model.py", "model")]:
    shutil.copyfile(source, deployment / name)
(deployment / "model").chmod(0o755)
server = subprocess.Popen([sys.executable, "-IB", "app/runtime/supervisor.py", "--listen",
                           "--max-tasks", str(2 * len(tasks))], stdin=subprocess.DEVNULL)
try:
    for _ in range(100):
        if Path("/run/mu.sock").exists():
            break
        time.sleep(0.05)
    for ui in ("run", "tui"):
        for case in tasks:
            print("Testing", ui, case, flush=True)
            subprocess.run(["/usr/bin/setpriv", "--nnp", sys.executable, "-IB", "tests/restricted/exercise.py",
                            "/tmp/build/mu", deployment, ui, case, "--source", "/baseline"],
                           user=1000, group=1000, extra_groups=[], timeout=760, check=True,
                           env={"PATH": "/usr/bin:/bin", "HOME": "/tmp/home", "LC_ALL": "C"})
            for _ in range(200):
                if not os.path.lexists("/lease") and not os.path.lexists("/sys/fs/cgroup/mu"):
                    break
                time.sleep(0.05)
            for path in ("/lease", "/sys/fs/cgroup/mu"):
                if os.path.lexists(path):
                    raise SystemExit("Unreleased lease")
            print("RETIRED", ui, case, flush=True)
    if server.wait(timeout=10) or Path("/run/mu.sock").exists():
        raise SystemExit("Deployment did not close")
finally:
    if server.poll() is None:
        server.kill()
        server.wait()
