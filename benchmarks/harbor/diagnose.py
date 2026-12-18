"""Inspect two public failure prefixes on their original worker. No scoring or retries."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tomllib

from harbor.models.task.task import Task
from local_agent import CONTEXT, MODEL, MuBudget, MuExecute, load_reader, mutation_failure, predict
from smoke import prepare, TASKS


def shape(args):
    """Record only which declared constraint the rejected proposal failed."""
    if set(args) != {"directory", "pattern"}:
        return "fields"
    directory, pattern = args["directory"], args["pattern"]
    if not isinstance(directory, str) or not isinstance(pattern, str):
        return "type"
    if directory != ".":
        if directory.startswith("/"):
            return "absolute_directory"
        if any(p in ("", ".", "..") for p in directory.split("/")):
            return "directory_component"
        if any(p.startswith(".") for p in directory.split("/")):
            return "hidden_directory"
    pattern = pattern.removeprefix("**/")
    if "/" in pattern:
        return "pattern_separator"
    if not pattern or len(pattern.encode()) > 256:
        return "pattern_length"
    return "other"


def overlap(args, reads):
    same = [r for r in reads if r["path"] == args["path"]]
    if not same:
        return "different_target"
    if len(same) == 2 and same[0]["offset"] + same[0]["bytes"] != same[1]["offset"]:
        return "noncontiguous"
    old, observed = args["old_text"], "".join(r["content"] for r in same)
    if old in observed:
        return "exact"
    if old.strip() and old.strip() in observed:
        return "outer_space"
    if old.split() and " ".join(old.split()) in " ".join(observed.split()):
        return "spacing"
    if old.split() and "".join(old.split()) in "".join(observed.split()):
        return "whitespace_removed"
    return "absent_from_reads"


def inspect(reader, proc, ref, agent, sequence):
    reads = []
    stats = dict(source=ref["source"], aligned=0, stop="different_input")
    for i, wanted in enumerate(ref["prompts"]):
        line = proc.stdout.readline()
        if i == 0 and hashlib.sha256(line).hexdigest() != ref["start"]:
            return stats
        packet = json.loads(line)
        messages = packet["messages"]
        messages[0]["content"] += agent.guidance
        response, row = predict(reader, packet, i)
        if row["prompt"] != wanted:
            return stats
        stats["aligned"] += 1
        if i:
            assert messages[-1]["role"] == "tool"
            obs = json.loads(messages[-1]["content"])
            if i == len(sequence):
                stats.update(stop="observed", status=obs["status"], proposed_same=False)
                if obs["status"] == "error":
                    if sequence[-1] == "edit_file":
                        stats.update(**mutation_failure(obs["output"]), overlap=overlap(args, reads))
                    else:
                        stats.update(shape=shape(args), generic=obs["output"] == "invalid tool or arguments")
                # No second attempt. Compare only with the next proposed action.
                if response and row["calls"] == [sequence[-1]]:
                    call, = response["choices"][0]["message"]["tool_calls"]
                    stats["proposed_same"] = args == json.loads(call["function"]["arguments"])
                return stats
            if obs["status"] != "ok":
                return dict(stats, stop="different_status")
            if sequence[i-1] == "read_file":
                reads.append(json.loads(obs["output"]))
        if not response or row["calls"] != [sequence[i]]:
            return dict(stats, stop="different_action")
        call, = response["choices"][0]["message"]["tool_calls"]
        args = json.loads(call["function"]["arguments"])
        proc.stdin.write(json.dumps(response).encode() + b"\n")
        proc.stdin.flush()


def main(task):
    source, digest = TASKS[task]
    directory = Path("upstream/tasks") / task
    case = task.split("-")[0]
    ref = json.loads(Path(__file__).with_name(case + ".json").read_text())
    name, checksum = prepare(directory, source, digest)
    worker = Path("original/build/mu-worker")
    if checksum != ref["checksum"] or hashlib.sha256(worker.read_bytes()).hexdigest() != ref["binary"]:
        raise ValueError("changed task or worker")
    agent = MuBudget if case == "eicrud" else MuExecute
    sequence = ["find_paths", "search_text", "search_text"]
    sequence += ["find_paths"] if case == "eicrud" else ["read_file", "read_file", "edit_file"]
    assert len(ref["prompts"]) == len(sequence) + 1
    config = tomllib.loads((directory / "task.toml").read_text())["environment"]
    reader = load_reader(Path(os.environ["MU_LOCAL_GGUF"]), CONTEXT)
    if reader[1] != MODEL:
        raise ValueError("unexpected model")
    container = subprocess.check_output(
        ["docker", "create", "-i", "--network", "none", "--cpus", str(config["cpus"]),
         "--memory", str(config["memory_mb"]) + "m", "--entrypoint", "/tmp/mu-worker",
         config["docker_image"], "--isolated-harbor", MODEL, agent.profile, Task(directory).instruction],
        text=True).strip()
    try:
        subprocess.run(["docker", "cp", worker, container + ":/tmp/mu-worker"], check=True)
        with subprocess.Popen(["docker", "start", "-ai", container],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            try:
                report = inspect(reader, proc, ref, agent, sequence)
            finally:
                proc.stdin.close()
                proc.wait(timeout=20)
    finally:
        subprocess.run(["docker", "rm", "-f", container], check=True, stdout=subprocess.DEVNULL)
    report.update(task=name, binary=ref["binary"], checksum=checksum, required=len(sequence) + 1)
    print(json.dumps(report))
    Path("results/diagnosis.json").write_text(json.dumps(report) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
