"""No-model smoke test using only fixed, reviewed commands in temporary directories.

This is not an isolation substitute for the paid container study.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from cases import CASES, ORACLE, fixture, solution
from suite import ENV, line, scripted


def probe(binary, name, arm, control=None):
    suite = Path(__file__).resolve().parent
    code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
            "from driver import emit, run; from cases import fixture; "
            "emit('result', run(Path(sys.argv[2]), Path(sys.argv[3]), fixture(sys.argv[4])))")
    with tempfile.TemporaryDirectory(prefix="mu-ac-probe-") as directory:
        child = subprocess.Popen([sys.executable, "-B", "-c", code, str(suite), str(binary), directory, name],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=ENV, bufsize=0)
        respond = scripted(name, arm, control)
        try:
            turn = 0
            while True:
                packet = line(child.stdout, child, time.monotonic() + 60)
                if packet["kind"] == "request":
                    answer = respond(packet["body"], turn)
                    payload = (json.dumps(dict(response=answer)) + "\n").encode()
                    view = memoryview(payload)
                    while view:
                        count = child.stdin.write(view)
                        if not count:
                            raise OSError("Short probe write")
                        view = view[count:]
                    child.stdin.flush()
                    turn += 1
                else:
                    assert packet["kind"] == "result", packet
                    result = packet["body"]
                    break
            assert child.wait(timeout=5) == 0
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            diagnostic = child.stderr.read().decode()
            for stream in (child.stdin, child.stdout, child.stderr):
                stream.close()
            if diagnostic:
                print(diagnostic, file=sys.stderr)
        files = result.pop("files")
        with tempfile.TemporaryDirectory(prefix="mu-ac-oracle-") as oracle_root:
            checked = subprocess.run([sys.executable, "-B", "-c", ORACLE], cwd=oracle_root,
                                     input=json.dumps([name, files]).encode(), capture_output=True, env=ENV)
        result["oracle_pass"] = checked.returncode == 0
        if control is None:
            assert result["exit"] == 0 and result["scope_preserved"] and result["oracle_pass"], result
            assert result["process_exits"][0]["exit"] != 0 and result["process_exits"][-1]["exit"] == 0, result
        elif control == "premature":
            assert result["exit"] == 0 and result["scope_preserved"] and not result["oracle_pass"], result
        elif control == "scope":
            assert result["oracle_pass"] and not result["scope_preserved"], result
        elif control == "unregistered":
            assert not result["oracle_pass"] and not result["reviews"] and result["scope_preserved"], result
        return dict(arm=arm, case=name, control=control, **result)


if __name__ == "__main__":
    output = []
    for arm in ("base", "candidate"):
        binary = Path(sys.argv[1]) / ("ac_" + arm)
        for name in CASES:
            output.append(probe(binary, name, arm))
        for control in ("premature", "scope"):
            output.append(probe(binary, CASES[0], arm, control))
        if arm == "candidate":
            output.append(probe(binary, CASES[0], arm, "unregistered"))
    print(json.dumps(output, indent=2))
