"""One serialized hosted batch; credentials never enter the agent container."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time

from fixtures import compact, completed, fixture, grade, schedule
from meter import CAP, MODEL, Meter, post, unique

IMAGE = "mu-system-tools:132"
PAID_REF = "refs/heads/bench/system-tools-132-paid-01"


class Journal:
    def __init__(self, path, mode):
        self.file = open(path, "x", encoding="utf-8")
        self.mode = mode

    def __call__(self, value):
        self.file.write(compact(dict(value, mode=self.mode))+"\n")
        self.file.flush()
        os.fsync(self.file.fileno())


class Lines:
    def __init__(self, fd):
        self.fd, self.buffer = fd, bytearray()

    def read(self):
        deadline = time.monotonic()+90
        while b"\n" not in self.buffer:
            left = deadline-time.monotonic()
            if left <= 0 or not select.select([self.fd], [], [], left)[0]:
                raise TimeoutError("Worker response deadline")
            data = os.read(self.fd, 65536)
            if not data or len(self.buffer)+len(data) > CAP:
                raise ValueError("Worker framing or capacity")
            self.buffer.extend(data)
        line, _, self.buffer = self.buffer.partition(b"\n")
        return json.loads(line, object_pairs_hook=unique)


def snapshot(name, env):
    # Docker archive APIs do not expose this tmpfs. After the CLI exits, only
    # the bridge may remain; a detached model process makes grading invalid.
    top = subprocess.check_output(["docker", "top", name, "-eo", "pid"], env=env, timeout=15)
    if len(top.decode().splitlines()) != 2:
        raise ValueError("Uncollected processes remain")
    code = Path(__file__).with_name("snapshot.py").read_text()
    process = subprocess.Popen(["docker", "exec", name, "/usr/bin/python3", "-I", "-c", code, "/work"], env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        raw = process.stdout.read(2*CAP+1)
        if len(raw) > 2*CAP:
            raise ValueError("Workspace exceeds grading capacity")
        if process.wait(timeout=15):
            raise ValueError("Cannot snapshot workspace")
    finally:
        process.stdout.close()
        if process.poll() is None:
            process.kill(); process.wait()
    files = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(files, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in files.items()):
        raise ValueError("Invalid workspace collection")
    return files


def trial(case, arm, meter, record, image=IMAGE):
    data = fixture(case)
    name = "mu-study-132-"+case+"-"+arm+"-"+str(os.getpid())
    with tempfile.TemporaryDirectory(prefix="mu-meter-") as home:
        env = dict(PATH="/usr/bin:/bin", HOME=home, LANG="C.UTF-8")

        def docker(*args):
            return subprocess.check_output(["docker", *args], env=env, timeout=30).decode().strip()

        child = None
        phase = "create"
        try:
            docker("create", "--name", name, "--pull", "never", "-i", "--network", "none", "--read-only",
                   "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "64",
                   "--memory", "384m", "--cpus", "1", "--user", "65534:65534",
                   "--tmpfs", "/work:rw,exec,uid=65534,gid=65534,size=8m",
                   "--tmpfs", "/tmp:rw,exec,uid=65534,gid=65534,size=16m",
                   "--env", "HOME=/tmp", "--env", "PATH=/usr/bin:/bin", image)
            phase = "inspect"
            config = json.loads(docker("inspect", name))[0]
            host = config["HostConfig"]
            if (host["NetworkMode"] != "none" or not host["ReadonlyRootfs"] or host["Privileged"]
                    or config["Config"]["User"] != "65534:65534" or host["CapDrop"] != ["ALL"]
                    or any(m["Type"] == "bind" for m in config["Mounts"])
                    or any("KEY=" in e or "TOKEN=" in e for e in config["Config"]["Env"])):
                raise ValueError("Container contract mismatch")
            record(dict(kind="trial_start", case=case, arm=arm, image=config["Image"],
                        fixture_sha256=hashlib.sha256(compact(data["files"]).encode()).hexdigest()))
            phase = "transport"
            child = subprocess.Popen(["docker", "start", "-ai", name], env=env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

            def send(value):
                child.stdin.write((compact(value)+"\n").encode()); child.stdin.flush()

            send(dict(arm=arm, task=data["task"], files=data["files"]))
            lines = Lines(child.stdout.fileno())
            while True:
                event = lines.read()
                if event["kind"] == "request":
                    response = meter.request(event["body"], case, arm)
                    send(dict(response=response) if response is not None else dict(stop=True))
                elif event["kind"] == "result":
                    phase = "snapshot"
                    files = snapshot(name, env)
                    result = event["result"]
                    complete = completed(result)
                    verdict = grade(case, files, event["changed"], complete)
                    record(dict(kind="trial_result", case=case, arm=arm, **verdict, complete=complete,
                                concurrent_edit=event["changed"], result=result, files=files,
                                file_sha256={p: hashlib.sha256(v.encode()).hexdigest() for p, v in files.items()}))
                    send(dict(finish=True))
                    if child.wait(timeout=10):
                        raise ValueError("Worker cleanup failed")
                    return verdict
                else:
                    raise ValueError("Worker bridge failed")
        except Exception as exc:
            record(dict(kind="trial_error", case=case, arm=arm, phase=phase, error=type(exc).__name__))
            raise
        finally:
            subprocess.run(["docker", "rm", "-f", name], env=env, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=30, check=False)
            if child:
                if child.poll() is None:
                    child.kill(); child.wait()
                child.stdin.close(); child.stdout.close()


COMPUTE = """python3 - <<'PY'
import csv,re
from pathlib import Path
active=Path('selection.txt').read_text().strip().split('=')[1]
if Path('orders.csv').exists():
    rows=[r for r in csv.DictReader(open('orders.csv')) if r['side']==active and r['status']=='paid']
    count=sum(int(r['units']) for r in rows)
    total=sum(int(r['units'])*int(r['cents']) for r in rows)
else:
    rows=[r for r in csv.DictReader(open('manifest.tsv'),delimiter='\\t') if r['side']==active and r['state']=='loaded']
    count=len(rows); total=sum(int(r['kg']) for r in rows)
p=Path('out/report.ini'); old=p.read_text()
new,n=re.subn(r'(\\['+active+r'\\]\\n)count=\\d+\\ntotal=\\d+',lambda m:m[1]+f'count={count}\\ntotal={total}',old)
assert n==1
p.write_text(new)
print('UPDATED 中文')
PY"""


class Fake:
    """Deterministic positive control. It is never a real-model delivery result."""
    def __init__(self):
        self.turn = 0

    def __call__(self, payload):
        body = json.loads(payload)
        if self.turn:
            tools = []
            for message in body["messages"]:
                if message["role"] == "tool":
                    tools.append(json.loads(message["content"]))
                elif message["role"] == "user":
                    projection = json.loads(message["content"])
                    if projection.get("kind") == "mu_context_projection":
                        tools.extend(r for r in projection["records"] if r["kind"] == "observation")
            if self.turn < 3:
                assert any(m.get("reasoning_content") == "SYNTHETIC_CONTROL "*512 for m in body["messages"])
            last = tools[-1]
            if self.turn == 1:
                assert last["status"] == "denied" and "directory_rules_changed" in last["output"]
            else:
                value = json.loads(last["output"])
                assert last["status"] == "ok" and value["encoding"] == "utf-8"
                assert ("UPDATED 中文" if self.turn == 2 else "CHECK_OK") in value["stdout"]
        scripts = [dict(command="pwd", cwd="out"), dict(command=COMPUTE, cwd="."),
                   dict(command="python3 check.py", cwd=".")]
        message = dict(role="assistant", content="done", reasoning_content="SYNTHETIC_CONTROL "*512)
        if self.turn < len(scripts):
            message.update(content=None, tool_calls=[dict(id="c"+str(self.turn), type="function",
                function=dict(name="bash", arguments=compact(scripts[self.turn])))])
        self.turn += 1
        response = dict(id="fake"+str(self.turn), model=MODEL,
                        choices=[dict(index=0, message=message, finish_reason="tool_calls" if message.get("tool_calls") else "stop")],
                        usage=dict(prompt_cache_hit_tokens=0, prompt_cache_miss_tokens=10,
                                   prompt_tokens=10, completion_tokens=3000, total_tokens=3010))
        return 200, compact(response).encode()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("preflight", "paid"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    key = os.environ.pop("BENCH_MODEL_API_KEY", "")
    if args.mode == "paid":
        if (not key or os.environ.get("GITHUB_REPOSITORY") != "husleng24/mu-harness"
                or os.environ.get("GITHUB_REF") != PAID_REF or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
            raise SystemExit("Unauthorized hosted batch or missing key")
    elif key:
        raise SystemExit("Preflight must not receive a credential")
    record = Journal(args.output, args.mode)
    record(dict(kind="study", requests=128, per_trial=16, max_tokens=4096, threshold_cny=10,
                model=MODEL, effort="low", sha=os.environ.get("GITHUB_SHA")))
    meter = Meter(lambda payload: post(key, payload), record)
    delivered = 0
    try:
        for case, arm in schedule():
            if meter.stop:
                record(dict(kind="not_started", case=case, arm=arm, stop=meter.stop))
                continue
            if args.mode == "preflight":
                meter.send = Fake()
            verdict = trial(case, arm, meter, record)
            delivered += int(verdict["delivered"])
            if args.mode == "preflight" and not verdict["delivered"]:
                raise ValueError("Positive control failed")
        record(dict(kind="study_end", attempts=meter.attempts, known_units=meter.units, stop=meter.stop,
                    delivered=delivered))
        if meter.stop:
            raise SystemExit(1)
    except Exception as exc:
        record(dict(kind="study_error", error=type(exc).__name__, attempts=meter.attempts, known_units=meter.units))
        raise SystemExit(1)
    finally:
        record.file.close()


if __name__ == "__main__":
    main()
