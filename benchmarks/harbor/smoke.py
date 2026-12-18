"""Run a pinned Harbor smoke task on a fresh, secret-free GitHub runner."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

# Harness Leaderboard v0.1.18 smoke sets. Image tags alone are mutable.
TERMINAL = ("harbor-framework/terminal-bench-2-1", "d49e28f1e4ddd13d289e85a5f312a66750951932")
DEEP = ("datacurve-ai/deep-swe", "0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea")
TASKS = {
    "configure-git-webserver": (TERMINAL, "ec4bd4a5223850005caf80b223cbd98adb8999dbc5326786169d7998db53b65f"),
    "portfolio-optimization": (TERMINAL, "b0ef263fdd85ca609faafead645c86c8a03f534178b3368e3eedc0a273b3fed9"),
    "rstan-to-pystan": (TERMINAL, "1b14d62b12dd1cb5420463579116a69e26fafc7d56745f8f896eb503a656b000"),
    "httpx-streaming-json-iteration": (DEEP, "6a1a4c89b26c0be7e26b760ce8b310b7cc68f930cce462efaaa3b2633a254955"),
    "tengo-destructuring-bindings": (DEEP, "84f553981b0f496936ca1d2aaf251f0be7673c06e207e7845860b4b59a815fc1"),
    "eicrud-keyset-pagination-cursor": (DEEP, "6da49d54a4d87382e407d946b90ea01aeed111ca6a84c46bbdf58391b0cd2a79"),
}
AGENTS = {"mu-local": "local_agent:MuLocal", "mu-inspect": "local_agent:MuInspect",
          "mu-checkpoint": "local_agent:MuCheckpoint", "mu-execute": "local_agent:MuExecute",
          "mu-budget": "local_agent:MuBudget", "mu-deliver": "local_agent:MuDeliver"}
PAIRS = {"continuity": ("mu-inspect", "mu-checkpoint"), "execution": ("mu-checkpoint", "mu-execute"),
         "budget": ("mu-execute", "mu-budget"), "delivery": ("mu-execute", "mu-deliver")}


def plan(suite):
    # The reader bridge requires an agent container without network access.
    jobs = []
    for task, (source, _) in TASKS.items():
        if suite == "paired":
            runs = ("mu-local", "mu-inspect") if source == DEEP else ["controls"]
        elif suite == "controls" or source == DEEP:
            runs = [suite]
        else:
            continue
        jobs.extend(dict(suite=run, task=task, repository=source[0], ref=source[1]) for run in runs)
    return jobs


def pull_image(image):
    # Two hosted VMs can hit Public ECR's pull limit in the same second.
    # Only retry this preparation step, before starting either control.
    for delay in (15, 60, 180, 0):
        result = subprocess.run(["docker", "pull", "--quiet", image], stderr=subprocess.PIPE, text=True)
        if result.returncode == 0:
            return
        print(result.stderr, flush=True)
        if not delay or "toomanyrequests: Rate exceeded" not in result.stderr:
            result.check_returncode()
        print(f"Image pull throttled. Waiting {delay}s before trying again.", flush=True)
        time.sleep(delay)


def prepare(path, source, digest):
    import tomllib

    from dirhash import dirhash

    if subprocess.check_output(["git", "-C", path, "rev-parse", "HEAD"], text=True).strip() != source[1]:
        raise ValueError("wrong task revision")
    task = tomllib.loads((path / "task.toml").read_text())
    env = task["environment"]
    if source == DEEP and (task["agent"]["network_mode"] != "no-network" or
                           task["verifier"]["network_mode"] != "no-network" or
                           task["verifier"]["environment_mode"] != "separate"):
        raise ValueError("unexpected DeepSWE isolation")
    image = env["docker_image"]
    pull_image(image)
    actual = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", image], text=True)
    if actual.strip() != "sha256:" + digest:
        raise ValueError("task image changed")
    root = subprocess.check_output(["docker", "info", "--format", "{{.DockerRootDir}}"], text=True).strip()
    free = shutil.disk_usage(root).free // 2**20
    required = env["storage_mb"]
    print(f"Docker storage after image pull: {free} MiB available, {required} MiB requested", flush=True)
    if free < required:
        raise RuntimeError("insufficient Docker storage; no trial started")
    return task["task"]["name"], dirhash(path, "sha256")


def summarize(data, name, checksum, agent, status):
    """Keep a measured zero distinct from a failed control or broken trial."""
    if (data["task_name"] != name or data["task_checksum"] != checksum or
            data["agent_info"]["name"] != agent):
        raise ValueError("unexpected task or agent")
    error = (data.get("exception_info") or {}).get("exception_type")
    rewards = (data.get("verifier_result") or {}).get("rewards") or {}
    reward = rewards.get("reward")
    valid = status == 0 and data.get("exception_info") is None and reward in (0, 1)
    if agent in ("nop", "oracle"):
        valid &= reward == int(agent == "oracle")
    if name.startswith("datacurve/"):
        valid &= data.get("verifier_environment_mode") == "separate"
        if agent == "nop":
            valid &= rewards.get("p2p") == 1 and rewards.get("f2p") == 0
        if agent == "oracle":
            valid &= rewards.get("p2p") == 1 and rewards.get("f2p") == 1
    record = dict(task=name, agent=agent, checksum=checksum, rewards=rewards, status=status, error=error)
    if agent in AGENTS:
        metadata = (data.get("agent_result") or {}).get("metadata") or {}
        valid &= bool(metadata.get("turns")) and metadata.get("stop") in (
            "complete", "worker_error", "generation_limit", "context_limit", "invalid_response")
        record["model"] = metadata
    return dict(record, valid=valid)


def trial(path, name, checksum, agent):
    status = subprocess.run(["harbor", "run", "-p", path, "-a", AGENTS.get(agent, agent), "-e", "docker",
                             "-n", "1", "-k", "1", "--max-retries", "0", "--job-name", agent,
                             "--no-force-build", "--delete", "--quiet"], check=False)
    result, = (Path("jobs") / agent).glob("*/result.json")
    record = summarize(json.loads(result.read_text()), name, checksum, agent, status.returncode)
    with Path("results/trials.jsonl").open("a") as log:
        print(json.dumps(record), file=log)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as report:
        reward = record["rewards"].get("reward")
        print(f"- {name} / {agent} — reward {reward}, valid {record['valid']}", file=report)
    if not record["valid"]:
        raise RuntimeError(f"invalid {agent} trial; do not score")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=["controls", "paired", *PAIRS, *AGENTS])
    parser.add_argument("task", nargs="?", choices=TASKS, help="omit to print the GitHub job matrix")
    args = parser.parse_args()
    if not args.task:
        print(json.dumps(dict(include=plan(args.suite))))
        return
    if args.suite == "paired":
        parser.error("paired creates a matrix, select one participant for an individual trial")
    source, digest = TASKS[args.task]
    if args.suite != "controls" and source != DEEP:
        parser.error("model evaluation requires a DeepSWE task")
    path = Path("upstream/tasks") / args.task
    name, checksum = prepare(path, source, digest)
    for agent in ["nop", "oracle"]:
        trial(path, name, checksum, agent)
    if args.suite != "controls":
        for agent in PAIRS.get(args.suite, (args.suite,)):
            trial(path, name, checksum, agent)


if __name__ == "__main__":
    main()
