"""Compare a read failure with the prior visible list. Do not export paths or file data."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tomllib

from harbor.models.task.task import Task
from check_long import reply
from local_agent import CONTEXT, MODEL, MuExecute, load_reader, predict
from smoke import prepare, TASKS

SEQUENCE = ["find_paths", "read_file", "find_paths"]


def summary(args, observations):
    first, read, last = args
    before, failure, after = observations
    assert failure["code"] == "read_open" and failure["cleanup_error"] == "none"
    path = read["path"]
    parent, _, name = path.rpartition("/")
    selected = next((m["type"] for m in before["matches"] if m["path"] == path), "unlisted")
    below = any(m["type"] == "directory" and path.startswith(m["path"] + "/") for m in before["matches"])
    assert selected in ("file", "directory", "unlisted")
    return dict(selection=selected, below_listed=below, at_root=not parent,
                initial_root=first["directory"] == ".", all_names=first["pattern"] == "*",
                initial_complete=before["complete"], initial_excluded=before["excluded"],
                final_root=last["directory"] == ".", final_parent=last["directory"] == (parent or "."),
                final_target=last["directory"] == path, final_recursive=last["pattern"].startswith("**/"),
                same_basename=last["pattern"].removeprefix("**/") == name,
                final_complete=after["complete"], final_count=len(after["matches"]))


def inspect(reader, proc, ref):
    report = dict(source=ref["source"], aligned=0, stop="different_input")
    args, observations = [], []
    for i, wanted in enumerate(ref["prompts"]):
        line = proc.stdout.readline()
        if not i and hashlib.sha256(line).hexdigest() != ref["start"]:
            return report, None
        packet = json.loads(line)
        messages = packet["messages"]
        messages[0]["content"] += MuExecute.guidance
        response, row = predict(reader, packet, i)
        if row["prompt"] != wanted:
            return report, None
        report["aligned"] += 1
        if i:
            obs = json.loads(messages[-1]["content"])
            assert messages[-1]["role"] == "tool"
            assert obs["status"] == ("error" if i == 2 else "ok")
            observations.append(json.loads(obs["output"]))
        if i == len(SEQUENCE):
            report.update(summary(args, observations), stop="observed", text_end=bool(response and not row["calls"]))
            return report, args[1]["path"]
        if not response or row["calls"] != [SEQUENCE[i]]:
            return dict(report, stop="different_action"), None
        call, = response["choices"][0]["message"]["tool_calls"]
        args.append(json.loads(call["function"]["arguments"]))
        proc.stdin.write(json.dumps(response).encode() + b"\n")
        proc.stdin.flush()


def check_name(container, path):
    # A separate deterministic scan, after the prefix has ended. Use only
    # the authorized discovery tool. Never copy a discovered path into a read.
    name = path.rsplit("/", 1)[-1]
    if "*" in name or len(name.encode()) > 256:
        return dict(probe="unsupported_pattern")
    control = ("find_paths", dict(directory=".", pattern="**/" + name))
    result = subprocess.check_output(["docker", "start", "-ai", container],
                                     input=reply(0, control) + reply(1, None), text=True, timeout=90)
    _, packet, done = map(json.loads, result.splitlines())
    assert done["outcomes"] == ["ok"] and done["dispatches"] == 2
    observation = json.loads(packet["messages"][-1]["content"])
    scan = json.loads(observation["output"])
    hits = scan["matches"]
    assert all(h["path"].rsplit("/", 1)[-1] == name for h in hits)
    return dict(probe="complete" if scan["complete"] else "partial", exact=any(h["path"] == path for h in hits),
                files=sum(h["type"] == "file" for h in hits), directories=sum(h["type"] == "directory" for h in hits))


def main():
    ref = json.loads(Path(__file__).with_name("open-input.json").read_text())
    task = "httpx-streaming-json-iteration"
    source, digest = TASKS[task]
    directory = Path("upstream/tasks") / task
    name, checksum = prepare(directory, source, digest)
    worker = Path("build/mu-worker")
    if not __debug__ or checksum != ref["checksum"] or hashlib.sha256(worker.read_bytes()).hexdigest() != ref["binary"]:
        raise ValueError("changed task or worker")
    assert len(ref["prompts"]) == len(SEQUENCE) + 1
    config = tomllib.loads((directory / "task.toml").read_text())["environment"]
    reader = load_reader(Path(os.environ["MU_LOCAL_GGUF"]), CONTEXT)
    if reader[1] != MODEL:
        raise ValueError("unexpected model")
    container = subprocess.check_output(
        ["docker", "create", "-i", "--network", "none", "--cpus", str(config["cpus"]),
         "--memory", str(config["memory_mb"]) + "m", "--entrypoint", "/tmp/mu-worker",
         config["docker_image"], "--isolated-harbor", MODEL, MuExecute.profile, Task(directory).instruction],
        text=True).strip()
    try:
        subprocess.run(["docker", "cp", worker, container + ":/tmp/mu-worker"], check=True)
        with subprocess.Popen(["docker", "start", "-ai", container], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            try:
                report, path = inspect(reader, proc, ref)
            finally:
                proc.stdin.close()
                proc.wait(timeout=20)
        if path:
            report.update(check_name(container, path))
    finally:
        subprocess.run(["docker", "rm", "-f", container], check=True, stdout=subprocess.DEVNULL)
    report.update(task=name, binary=ref["binary"], checksum=checksum, required=len(SEQUENCE) + 1)
    print(json.dumps(report))
    Path("results/open-probe.json").write_text(json.dumps(report) + "\n")


if __name__ == "__main__":
    main()
