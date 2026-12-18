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
# Readiness checks only. Neither task belongs to the six paired positions.
TERMINAL_41 = ("harbor-framework/terminal-bench", "4070d6cef56a7d20cb5dc98d5e10ada88a6b9440")
PRO_V2 = ("scaleapi/SWE-bench_Pro-os", "66f92766bba642462d4bbe5479e83f91f9211862")
TRANSFER = {
    "music-harmony": (TERMINAL_41, None),  # Upstream Dockerfile pins its base by digest.
    ("instance_internetarchive__openlibrary-0dc5b20fa186f9714f8a838178597e69f549d026"
     "-v2d9a6c849c60ed19fd0858ce9e40b7cc8e097e59"): (
         PRO_V2, "0003189c04b4dd80352f9fd604e978c11299885b1519fc1732d3661d48e384a6"),
}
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


def task_folder(source):
    return "v2/tasks" if source == PRO_V2 else "tasks"


def plan(suite):
    # The reader bridge requires an agent container without network access.
    jobs = []
    tasks = TRANSFER if suite == "transfer" else TASKS
    for task, (source, _) in tasks.items():
        if suite in ("controls", "transfer"):
            runs = ["controls"]
        elif suite == "paired":
            runs = ("mu-local", "mu-inspect") if source == DEEP else ["controls"]
        elif source == DEEP:
            runs = [suite]
        else:
            continue
        jobs.extend(dict(suite=run, task=task, repository=source[0], ref=source[1], folder=task_folder(source))
                    for run in runs)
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
    if source == TERMINAL_41:
        # This task builds a digest-pinned Dockerfile from the upstream tree.
        if env["gpus"] or "docker_image" in env or task["verifier"]["environment_mode"] != "separate":
            raise ValueError("unexpected Terminal-Bench CPU task")
    else:
        if source == PRO_V2 and task["agent"]["network_mode"] != "no-network":
            raise ValueError("unexpected agent network")
        image = env["docker_image"]
        pull_image(image)
        actual = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", image], text=True)
        print(f"Task image: {actual.strip()}", flush=True)
        if actual.strip() != "sha256:" + digest:
            raise ValueError("task image changed")
    root = subprocess.check_output(["docker", "info", "--format", "{{.DockerRootDir}}"], text=True).strip()
    free = shutil.disk_usage(root).free // 2**20
    required = env["storage_mb"]
    print(f"Docker storage: {free} MiB available, {required} MiB requested", flush=True)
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


def run_harbor(path, job, agent, *options):
    status = subprocess.run(["harbor", "run", "-p", path, "-a", agent, *options, "-e", "docker",
                             "-n", "1", "-k", "1", "--max-retries", "0", "--job-name", job,
                             "--no-force-build", "--delete", "--quiet"], check=False)
    result, = (Path("jobs") / job).glob("*/result.json")
    return result, status.returncode


def publish(record):
    name, agent = record["task"], record.get("replay", record["agent"])
    with Path("results/trials.jsonl").open("a") as log:
        print(json.dumps(record), file=log)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as report:
        reward = record["rewards"].get("reward")
        print(f"- {name} / {agent} — reward {reward}, valid {record['valid']}", file=report)
    if not record["valid"]:
        raise RuntimeError(f"invalid {agent} trial; do not score")


def trial(path, name, checksum, agent):
    result, status = run_harbor(path, agent, AGENTS.get(agent, agent))
    publish(summarize(json.loads(result.read_text()), name, checksum, agent, status))


def replay_control(path, name, checksum, control):
    # Use the upstream replay agent in a fresh sandbox. Keep the public
    # reference patch distinct from the model.patch of a real participant.
    source = Path("jobs") / control
    original, = source.glob("*/result.json")
    patch = original.parent / "agent/reference.diff"
    if control == "oracle":
        patch.parent.mkdir(exist_ok=True)
        shutil.copyfile(path / "solution/gold_patch.diff", patch)
    job = "replay-" + control
    result, status = run_harbor(path, job, "patch_replay:PatchReplayAgent", "-m", "replay",
                                "--ak", f"source_job={source.resolve()}", "--ak", "patch_name=reference.diff")
    record = summarize(json.loads(result.read_text()), name, checksum, "patch-replay-agent", status)
    receipt = json.loads((result.parent / "agent/replay.json").read_text())
    expected = control == "oracle"
    applied = receipt.get("patch") == str(patch.resolve()) and receipt.get("apply_rc") == 0
    record.update(replay=job, applied=applied)
    record["valid"] &= (receipt["task"] == path.name and record["rewards"].get("reward") == int(expected)
                        and (applied if expected else receipt["patch"] is None))
    publish(record)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=["controls", "paired", "transfer", "environment", *PAIRS, *AGENTS])
    tasks = TASKS | TRANSFER
    parser.add_argument("task", nargs="?", choices=tasks, help="omit to print the GitHub job matrix")
    args = parser.parse_args()
    if not args.task:
        print(json.dumps(dict(include=plan(args.suite))))
        return
    if args.suite in ("paired", "transfer"):
        parser.error("select one participant or controls for an individual trial")
    source, digest = tasks[args.task]
    if args.suite != "controls" and source != DEEP:
        parser.error("this suite requires a DeepSWE task")
    path = Path("upstream", task_folder(source), args.task)
    name, checksum = prepare(path, source, digest)
    if args.suite == "environment":
        from check_environment import check
        check(path, checksum, digest)
        return
    for agent in ["nop", "oracle"]:
        trial(path, name, checksum, agent)
    if source == PRO_V2:
        os.environ["PYTHONPATH"] = str(Path("upstream/v2/tooling").resolve())
        for control in ("nop", "oracle"):
            replay_control(path, name, checksum, control)
    if args.suite != "controls":
        for agent in PAIRS.get(args.suite, (args.suite,)):
            trial(path, name, checksum, agent)


if __name__ == "__main__":
    main()
