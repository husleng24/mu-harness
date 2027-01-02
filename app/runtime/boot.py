#!/usr/bin/python3 -IB
"""Installed as /job in the dedicated initramfs. Build only the trusted release."""
import os
from pathlib import Path
import subprocess
import sys


def prepare():
    if os.geteuid() != 0 or not all(Path(name).is_file() for name in ("/privileged", "/suite", "/worker.py")):
        raise SystemExit("Requires the operator-built disposable image")
    if os.listdir("/sys/class/net") != ["lo"] or Path("/tmp/build").exists():
        raise SystemExit("Requires a fresh offline boot")
    for args in (["cmake", "-S", "/src", "-B", "/tmp/build", "-DCMAKE_BUILD_TYPE=Release",
                  "-DMU_BUILD_DEEPSEEK=ON", "-DMU_BUILD_STORE=ON", "-DMU_BUILD_TUI=ON", "-DMU_BUILD_TESTS=OFF"],
                 ["cmake", "--build", "/tmp/build", "--target", "mu-repository-worker", "mu", "--parallel", "4"]):
        subprocess.run(["/usr/bin/setpriv", "--nnp", *args], user=1000, group=1000, extra_groups=[],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, env={
                           "PATH": "/usr/bin:/bin", "HOME": "/tmp/home", "LC_ALL": "C"},
                       check=True, timeout=300)


if __name__ == "__main__":
    prepare()
    os.execv(sys.executable, [sys.executable, "-IB", "/src/app/runtime/supervisor.py", "--stdio"])
