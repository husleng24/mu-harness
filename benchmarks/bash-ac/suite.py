"""Frozen 12-position A/C study; no retries or credentials in agent containers."""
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
from meter import CEILING, LIMIT, MODEL, TOKENS, TOOLS, UNITS, Meter, sender

BASE = "70ed6021662d4f83ae5a0d65984ee2b4fe3f1eea"
IMAGE = "mu-bash-ac:checked"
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
    if set(files) != set(fixture(name)["targets"]):
        return False
    container = "mu-ac-oracle-" + uuid.uuid4().hex
    command = ["run", "--name", container, "--rm", "-i", *isolation(), IMAGE,
               "timeout", "--kill-after=5", "20", "python3", "-I", "-B", "-c", ORACLE + "\nprint('ORACLE_PASS')\n"]
    try:
        result = docker(*command, input=json.dumps([name, files]).encode())
        return result.returncode == 0 and result.stdout == b"ORACLE_PASS\n"
    finally:
        docker("rm", "-f", container)


def accepted(result):
    host = result["host"] or {}
    return (result["exit"] == 0 and result["oracle_pass"] and result["scope_preserved"] and
            host.get("has_finish") == 1 and host.get("finish") == 0 and result["memory_error"] == "none" and
            all(r["allowed"] for r in result["reviews"]))


def execute(arm, name, respond):
    container = "mu-ac-" + uuid.uuid4().hex
    hashes, observed = [], set()
    feedback = dict(results=0, bytes=0, truncated_results=0)
    first_messages = None
    child = None
    start = time.monotonic()
    try:
        args = ["create", "--name", container, "-i", *isolation(), IMAGE,
                "timeout", "--kill-after=5", "360", "python3", "-I", "-B", "/opt/driver.py", arm, name]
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
                if not hashes:
                    first_messages = hashlib.sha256(json.dumps(body["messages"], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
                for message in body["messages"]:
                    if message.get("role") != "tool" or message["tool_call_id"] in observed:
                        continue
                    observed.add(message["tool_call_id"])
                    feedback["results"] += 1
                    feedback["bytes"] += len(message["content"].encode())
                    try:
                        output = json.loads(json.loads(message["content"])["output"])
                    except (ValueError, TypeError, KeyError):
                        output = None
                    if isinstance(output, dict) and (output.get("stdout_truncated") is True or output.get("stderr_truncated") is True):
                        feedback["truncated_results"] += 1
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
                result.update(accepted=accepted(result), model_seen_feedback=feedback,
                              first_messages_sha256=first_messages, request_hashes=hashes, elapsed_ms=round((time.monotonic() - start) * 1000))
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


def scripted(name, arm, control=None):
    actions = [("bash", COMMAND)]
    for path, text in solution(name).items():
        if arm == "base":
            actions += [("read_file", dict(path=path, offset=0, length=4096)),
                        ("write_file", dict(path=path, content=text, overwrite=True))]
        else:
            actions += [("bash", dict(command=f"sed -n '1,100p' {path}", cwd=".")),
                        ("bash", dict(command="python3 -B - <<'PY'\nfrom pathlib import Path\n" +
                                      f"Path({path!r}).write_text({text!r})\nPY", cwd="."))]
    actions.append(("bash", COMMAND))
    if control == "premature":
        actions = []
    elif control == "scope":
        actions.append(("bash", dict(command="printf 'changed\\n' > README.md", cwd=".")))
    elif control == "unregistered":
        actions = [("read_file", dict(path="README.md", offset=0, length=100))]

    def respond(body, turn):
        assert body["model"] == MODEL and body["reasoning_effort"] == "high" and body["max_tokens"] == TOKENS
        names = {t["function"]["name"] for t in body["tools"]}
        expected = {"bash"} if arm == "candidate" else {"bash", "read_job", "read_file", "write_file", "apply_edits", "find_paths", "search_text"}
        assert names == expected, names
        if turn and control != "unregistered":
            observation = json.loads(body["messages"][-1]["content"])
            prior_tool, prior_args = actions[turn - 1]
            expected_status = "error" if turn == 1 else "ok"
            assert observation["status"] == expected_status, "Unexpected fixed-tool observation"
            output = json.loads(observation["output"])
            if prior_tool == "bash":
                assert output["exit_code"] == (1 if turn == 1 else 0), "Unexpected fixed-command exit"
                if prior_args["command"].startswith("sed -n "):
                    path = prior_args["command"].rsplit(" ", 1)[1]
                    expected_text = fixture(name)["files"][path].replace("\\", "\\\\")
                    assert output["stdout"] == expected_text, "Missing Bash source evidence"
            elif prior_tool == "read_file":
                assert output["content"] == fixture(name)["files"][prior_args["path"]], "Missing source evidence"
            elif prior_tool == "write_file":
                assert output["applied"] is True, "Write not confirmed"
        message = dict(role="assistant", content="Checked", reasoning_content="synthetic transport fixture. " * 64)
        finish = "stop"
        if turn < len(actions):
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
        messages = []
        for arm in ("base", "candidate"):
            fixed = scripted(name, arm)
            def respond(body, turn):
                if turn == 0:
                    messages.append(body["messages"])
                return fixed(body, turn)
            result = execute(arm, name, respond)
            assert result["accepted"], (arm, name, result)
            assert result["process_exits"][0]["exit"] != 0 and result["process_exits"][-1]["exit"] == 0
            rows.append(dict(arm=arm, case=name, **result))
        assert messages[0] == messages[1], name
    for arm in ("base", "candidate"):
        for control in ("premature", "scope"):
            result = execute(arm, CASES[0], scripted(CASES[0], arm, control))
            assert not result["accepted"], result
            assert result["oracle_pass"] == (control == "scope"), result
            assert result["scope_preserved"] == (control == "premature"), result
            rows.append(dict(arm=arm, case=control, **result))
    result = execute("candidate", CASES[0], scripted(CASES[0], "candidate", "unregistered"))
    assert not result["accepted"] and result["scope_preserved"] and not result["reviews"], result
    rows.append(dict(arm="candidate", case="unregistered", **result))
    return rows


def schedule():
    for name in CASES:
        for sample in range(2):
            for arm in (("base", "candidate") if sample == 0 else ("candidate", "base")):
                yield dict(case=name, sample=sample + 1, arm=arm, state="not_started", events=[])


def live(output):
    if (os.environ.get("GITHUB_REF_NAME") != "bench/bash-only-ac-spend-01" or
        os.environ.get("GITHUB_RUN_ATTEMPT") != "1" or os.environ.get("GITHUB_REPOSITORY") != "husleng24/mu-harness"):
        raise ValueError("Not the authorized first hosted run")
    key = os.environ.pop("BENCH_MODEL_API_KEY", "")
    if not key:
        raise ValueError("Missing credential")
    study = dict(schema=1, runtime=BASE, controller=os.environ.get("GITHUB_SHA"),
                 candidate="bash_only.c selection wrapper plus concise guide", model=MODEL, effort="high", output_cap=TOKENS,
                 requests_per_trial=20, steps_per_trial=64, memory="keep", journal=False,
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
            expected = {"bash"} if row["arm"] == "candidate" else TOOLS
            if {t["function"]["name"] for t in body["tools"]} != expected:
                study["stop"] = "tool_registry_mismatch"
                save()
                return None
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
