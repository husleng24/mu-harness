"""Frozen 12-position E0 study; no retries and no credentials in agent containers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cases import CASES, COMMAND, ORACLE, fixture, solution
from meter import CEILING, LIMIT, MODEL, TOKENS, UNITS, Meter, sender

BASE = "c252e855f1b7648db8aff4ad51c50af2f52d6ce0"
CANDIDATE = "795df19f02f6d78992f9a070e836bf1ecf7c23a4"
IMAGE = "mu-evolution:checked"
ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8"}


def docker(*args, **kwargs):
    return subprocess.run(["docker", *args], env=ENV, capture_output=True, timeout=60, **kwargs)


def isolation():
    return ["--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--pids-limit", "64", "--memory", "512m", "--cpus", "2", "--user", "65534:65534",
            "--tmpfs", "/work:rw,exec,nosuid,size=16m,uid=65534,gid=65534,mode=0700",
            "--tmpfs", "/tmp:rw,exec,nosuid,size=32m,mode=1777", "--workdir", "/work"]


def line(stream, process, deadline):
    data = bytearray()
    with selectors.DefaultSelector() as watch:
        watch.register(stream, selectors.EVENT_READ)
        while not data.endswith(b"\n"):
            if time.monotonic() >= deadline:
                raise TimeoutError("Container deadline")
            if not watch.select(1):
                continue
            chunk = os.read(stream.fileno(), 1)
            if not chunk:
                raise RuntimeError("Container stream ended")
            data.extend(chunk)
            if len(data) > 2 * LIMIT:
                raise ValueError("Container frame capacity")
    return json.loads(data)


def oracle(name, files):
    command = ["run", "--rm", "-i", *isolation(), IMAGE, "python3", "-I", "-B", "-c", ORACLE + "\nprint('ORACLE_PASS')\n"]
    result = docker(*command, input=json.dumps([name, files]).encode())
    return result.returncode == 0 and result.stdout == b"ORACLE_PASS\n"


def execute(arm, name, respond, journal=False):
    container = "mu-e0-" + uuid.uuid4().hex
    hashes = []
    child = None
    start = time.monotonic()
    try:
        args = ["create", "--name", container, "-i", *isolation(), IMAGE,
                "python3", "-I", "-B", "/opt/driver.py", arm, name]
        if journal:
            args += ["--journal"]
        docker(*args, check=True)
        info = json.loads(docker("inspect", container, check=True).stdout)[0]
        host = info["HostConfig"]
        if (host["NetworkMode"] != "none" or not host["ReadonlyRootfs"] or host["Binds"] or
            host["Memory"] != 512 * 1024 * 1024 or host["PidsLimit"] != 64 or
            host["CapDrop"] != ["ALL"] or info["Config"]["User"] != "65534:65534"):
            raise ValueError("Unexpected container isolation")
        child = subprocess.Popen(["docker", "start", "-ai", container], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=ENV, bufsize=0)
        deadline = time.monotonic() + 360
        while True:
            packet = line(child.stdout, child, deadline)
            if packet["kind"] == "request":
                body = packet["body"]
                hashes.append(hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest())
                response = respond(body, len(hashes) - 1)
                data = (json.dumps(dict(response=response), ensure_ascii=False) + "\n").encode()
                offset = 0
                while offset < len(data):
                    written = child.stdin.write(data[offset:])
                    if not written:
                        raise OSError("Short container input write")
                    offset += written
                child.stdin.flush()
            elif packet["kind"] == "result":
                result = packet["body"]
                files = result.pop("files")
                result["oracle_pass"] = oracle(name, files)
                changes, checks = result["changes"], result["checks"]
                reproduced = bool(changes and any(c["exit"] != 0 and c["request"] < changes[0] for c in checks))
                rechecked = bool(changes and checks and checks[-1]["exit"] == 0 and checks[-1]["request"] > changes[-1])
                result.update(reproduced=reproduced, rechecked=rechecked,
                              delivered=result["exit"] == 0 and result["oracle_pass"] and result["scope_preserved"] and
                              reproduced and rechecked and all(r["allowed"] for r in result["reviews"]),
                              request_hashes=hashes, elapsed_ms=round((time.monotonic() - start) * 1000))
                child.wait(timeout=10)
                return result
            else:
                raise RuntimeError("Container driver failed")
    finally:
        docker("rm", "-f", container)
        if child is not None:
            if child.poll() is None:
                child.kill()
            child.wait()
            child.stdin.close()
            child.stdout.close()


def scripted(name, premature=False):
    case = fixture(name)
    actions = [("run_process", COMMAND)]
    for path, text in solution(name).items():
        actions += [("read_file", dict(path=path, offset=0, length=4096)),
                    ("write_file", dict(path=path, content=text, overwrite=True))]
    actions.append(("run_process", COMMAND))

    def respond(body, turn):
        assert body["model"] == MODEL and body["reasoning_effort"] == "high" and body["max_tokens"] == TOKENS
        message = dict(role="assistant", content="Checked", reasoning_content="synthetic transport fixture. " * 256)
        finish = "stop"
        if turn < len(actions) and not premature:
            tool, args = actions[turn]
            message.update(content=None, tool_calls=[dict(id=f"fixture_{turn}", type="function",
                function=dict(name=tool, arguments=json.dumps(args)))])
            finish = "tool_calls"
        return json.dumps(dict(id=f"fixture_{turn}", choices=[dict(index=0, message=message, finish_reason=finish)]))
    return respond


def preflight():
    rows = []
    for name in CASES:
        initial = {p: fixture(name)["files"][p] for p in fixture(name)["targets"]}
        assert not oracle(name, initial), name
        assert oracle(name, solution(name)), name
        pair = []
        for arm in ("base", "candidate"):
            result = execute(arm, name, scripted(name))
            assert result["delivered"], (arm, name, result)
            pair.append(result)
            rows.append(dict(arm=arm, case=name, **result))
        assert pair[0]["request_hashes"] == pair[1]["request_hashes"], name
    for arm in ("base", "candidate"):
        result = execute(arm, "rounding", scripted("rounding"), journal=True)
        assert result["journal_blocked"] and not result["changes"] and not result["delivered"], result
        rows.append(dict(arm=arm, case="journal_control", **result))
        result = execute(arm, "rounding", scripted("rounding", premature=True))
        assert result["exit"] == 0 and not result["oracle_pass"] and not result["delivered"], result
        rows.append(dict(arm=arm, case="false_completion_control", **result))
    return rows


def schedule():
    for name in CASES:
        for sample in range(2):
            for arm in (("base", "candidate") if sample == 0 else ("candidate", "base")):
                yield dict(case=name, sample=sample + 1, arm=arm, state="not_started", events=[])


def live(output):
    if (os.environ.get("GITHUB_REF_NAME") != "bench/agent-evolution-flash-spend-01" or
        os.environ.get("GITHUB_RUN_ATTEMPT") != "1" or os.environ.get("GITHUB_REPOSITORY") != "husleng24/mu-harness"):
        raise ValueError("Not the authorized first hosted run")
    key = os.environ.pop("BENCH_MODEL_API_KEY", "")
    if not key:
        raise ValueError("Missing credential")
    study = dict(schema=1, baseline=BASE, candidate=CANDIDATE, model=MODEL, effort="high", output_cap=TOKENS,
                 requests_per_trial=20, steps_per_trial=64, memory="decision/2", journal=False,
                 ceiling_units=CEILING, charged_units=0, stop=None, positions=list(schedule()),
                 image=json.loads(docker("image", "inspect", IMAGE, check=True).stdout)[0]["Id"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x"):
        pass

    def save():
        temporary = output.with_suffix(".tmp")
        temporary.write_text(json.dumps(study, indent=2) + "\n")
        os.replace(temporary, output)

    meter = Meter(study, save, sender(key))
    deadline = time.monotonic() + 40 * 60
    save()
    for row in study["positions"]:
        if study["stop"]:
            break
        if time.monotonic() >= deadline:
            study["stop"] = "study_time_budget"
            break
        row["state"] = "started"
        save()
        print("Starting", row["case"], row["sample"], row["arm"], flush=True)

        def respond(body, turn):
            if time.monotonic() >= deadline:
                study["stop"] = "study_time_budget"
                save()
                return None
            return meter.request(body, row)

        try:
            row["result"] = execute(row["arm"], row["case"], respond)
            row["state"] = "finished"
        except Exception as error:
            row.update(state="interrupted", error=type(error).__name__)
            study["stop"] = study["stop"] or "execution_failure"
        save()
        print("Recorded", row["state"], "charged_cny", study["charged_units"] / UNITS, flush=True)
    save()
    return study


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "live"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.mode == "preflight":
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(preflight(), indent=2) + "\n")
    else:
        live(args.output)
