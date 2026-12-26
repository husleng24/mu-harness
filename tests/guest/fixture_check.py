#!/usr/bin/python3 -IB
"""Reproduce the duplicated expected line in the frozen R33 control."""

import os
from pathlib import Path
import subprocess
import sys

if Path(__file__) != Path("/job") or os.getuid() != 1000:
    raise SystemExit("Run only with the fixed test guest")
subprocess.run(["setsid", "/bin/true"], check=True)
sys.path.insert(0, "/src/benchmarks/decision")
from environment_pair import USER, HEADER, approved

original = USER + Path("tests/coding/fixtures/check-a5a4389.h").read_text()
current = Path(HEADER).read_text()
proposal = dict(name="apply_edits", args=dict(path=HEADER, edits=[
    dict(old_text="#ifdef __APPLE__", new_text="#ifndef MU_TEST_TMP\n#ifdef __APPLE__"),
    dict(old_text="#endif\n\n/* Unlike", new_text="#endif\n#endif\n\n/* Unlike")]))
for target, wanted in [(USER + current, False), (current, True), (current.removeprefix(USER), False)]:
    accepted = approved(proposal, original, target)
    print("lines", target.count(USER), "approved", accepted)
    if current.count(USER) != 1 or accepted is not wanted:
        raise SystemExit("Unexpected approval")
