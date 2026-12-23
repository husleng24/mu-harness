"""Run both actual CLI binaries with a credential-free synthetic Chat transport."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from fixtures import compact, completed, fixture, grade, schedule
from meter import Meter
from run import Fake, Lines


def main():
    if os.getuid() == 0:
        raise SystemExit("Run transport controls as an ordinary user")
    binaries = dict(zip(("base", "lean"), map(lambda p: str(Path(p).resolve()), sys.argv[1:])))
    if len(binaries) != 2:
        raise SystemExit("Expected base and lean binaries")
    initials = {}
    for case, arm in schedule():
        data = fixture(case)
        records = []
        meter = Meter(Fake(), records.append)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command = [sys.executable, "-B", str(Path(__file__).with_name("worker.py"))]
            child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     env=dict(PATH="/usr/bin:/bin", HOME=directory, LANG="C.UTF-8",
                                              ASAN_OPTIONS="detect_leaks=1", UBSAN_OPTIONS="halt_on_error=1"))
            try:
                def send(value):
                    child.stdin.write((compact(value)+"\n").encode()); child.stdin.flush()
                send(dict(arm=arm, task=data["task"], files=data["files"], workspace=directory, binary=binaries[arm]))
                lines = Lines(child.stdout.fileno())
                while True:
                    event = lines.read()
                    if event["kind"] == "request":
                        response = meter.request(event["body"], case, arm)
                        assert response is not None, (case, arm, meter.stop)
                        send(dict(response=response))
                    elif event["kind"] == "result":
                        result = event["result"]
                        files = {str(p.relative_to(root)): p.read_text() for p in root.rglob("*") if p.is_file()}
                        complete = completed(result)
                        assert grade(case, files, event["changed"], complete)["delivered"], (case, arm, result)
                        assert "SYNTHETIC_CONTROL" not in compact(result)+compact(records)
                        assert len(result["reviews"]) == 2
                        send(dict(finish=True))
                        assert child.wait(timeout=10) == 0
                        break
                    else:
                        raise AssertionError(event)
            finally:
                if child.poll() is None:
                    child.kill(); child.wait()
                child.stdin.close(); child.stdout.close()
        initials[case, arm] = records[0]["common_input_sha256"]
        print(case, arm, "passed", meter.attempts, "synthetic requests")
    for case, arm in schedule():
        assert initials[case, "base"] == initials[case, "lean"]
    for arm, binary in binaries.items():
        data = fixture("cafe-east")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            child = subprocess.Popen([sys.executable, "-B", str(Path(__file__).with_name("worker.py"))],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                env=dict(PATH="/usr/bin:/bin", HOME=directory, LANG="C.UTF-8",
                         ASAN_OPTIONS="detect_leaks=1", UBSAN_OPTIONS="halt_on_error=1"))
            try:
                def send(value):
                    child.stdin.write((compact(value)+"\n").encode()); child.stdin.flush()
                lines = Lines(child.stdout.fileno())
                send(dict(arm=arm, task=data["task"], files=data["files"], workspace=directory, binary=binary))
                assert lines.read()["kind"] == "request"
                send(dict(stop=True))
                event = lines.read()
                assert event["kind"] == "result" and not event["changed"]
                result = event["result"]
                assert result["error"] == "controller_stop" and result["exit"] > 0
                assert not result["reviews"] and not completed(result)
                assert {str(p.relative_to(root)): p.read_text() for p in root.rglob("*") if p.is_file()} == data["files"]
                send(dict(finish=True))
                assert child.wait(timeout=10) == 0
            finally:
                if child.poll() is None:
                    child.kill(); child.wait()
                child.stdin.close(); child.stdout.close()
        print(arm, "controller stop passed without actions")


if __name__ == "__main__":
    main()
