"""Compare process prerequisites in the original offline DeepSWE images, without a model."""
import json
from pathlib import Path
import subprocess

from check_long import reply

CHECKS = {
    "httpx-streaming-json-iteration": ["python", "-m", "pytest", "--version"],
    "tengo-destructuring-bindings": ["go", "test", "-run", "^$", "."],
    "eicrud-keyset-pagination-cursor": ["jest", "--version"],
}
IDENTITY = ["sh", "-ec", "git var GIT_AUTHOR_IDENT >/dev/null && git var GIT_COMMITTER_IDENT >/dev/null"]
ISOLATION = ["--network=none", "-w", "/app"]


def worker(image, commands, prefix):
    container = subprocess.check_output(
        ["docker", "create", "-i", *ISOLATION, "--entrypoint", "/tmp/worker", image,
         "--isolated-harbor", "fixture", "--long", "Check repository prerequisites."], text=True).strip()
    try:
        subprocess.run(["docker", "cp", "build/mu-worker", container + ":/tmp/worker"], check=True)
        responses = [reply(i, ("run_process", dict(cwd=".", argv=prefix + args)))
                     for i, args in enumerate(commands.values())]
        output = subprocess.check_output(["docker", "start", "-ai", container],
                                         input="".join(responses) + reply(len(responses), None),
                                         text=True, timeout=160)
    finally:
        subprocess.run(["docker", "rm", "-f", container], check=True, stdout=subprocess.DEVNULL)
    _, *replies, summary = map(json.loads, output.splitlines())
    if (len(replies) != len(commands) or summary["executed"] != len(commands)
            or summary["observations"] != len(commands) or summary["finish"] != 0):
        raise ValueError("incomplete prerequisite check")
    results = {}
    for i, (name, packet) in enumerate(zip(commands, replies, strict=True)):
        message = packet["messages"][-1]
        if message["role"] != "tool" or message["tool_call_id"] != f"c{i}":
            raise ValueError("missing process feedback")
        observation = json.loads(message["content"])
        result = json.loads(observation["output"])
        if (result["error"] not in ("none", "launch", "process_exit")
                or (result["error"] == "none") != (observation["status"] == "ok")):
            raise ValueError("unexpected process outcome")
        results[name] = {k: result[k] for k in ("error", "exit_code", "launch_errno")}
    return results


def check(path, checksum, digest):
    import tomllib

    task = tomllib.loads((path / "task.toml").read_text())
    image = "sha256:" + digest
    native = ["docker", "run", "--rm", *ISOLATION, "--entrypoint", "/bin/sh", image, "-ec"]
    # Read only the public image's own defaults. No runner variables, mounts or network.
    # Eicrud pins an abbreviated ID. Make Git prove it resolves uniquely to HEAD.
    base = task["metadata"]["base_commit_hash"]
    head, expected, search, home = subprocess.check_output(
        [*native, 'git rev-parse HEAD; git rev-parse --verify --end-of-options "$1^{commit}"; '
                  'printf "%s\\n" "$PATH" "$HOME"', "checkout", base], text=True, timeout=30).splitlines()
    if head != expected or not search or not home.startswith("/"):
        raise ValueError("unexpected image checkout or defaults")
    commands = {"git": IDENTITY, "test": CHECKS[path.name]}
    reference = {}
    for name, argv in commands.items():
        result = subprocess.run([*native, 'exec "$@"', "reference", *argv], timeout=130,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode < 0 or result.returncode == 125:
            raise ValueError("unexpected reference termination")
        reference[name] = result.returncode
    # A fresh checkout per arm prevents a warmed Go cache from crossing arms.
    data = dict(task=path.name, checksum=checksum, image=image, head=head, reference=reference)
    for tag, prefix in (("default", []), ("path", ["env", "PATH=" + search]),
                        ("path_home", ["env", "PATH=" + search, "HOME=" + home])):
        data[tag] = worker(image, commands, prefix)
    # A synthetic identity for this command only. Do not touch config, refs or files.
    identity = ["env", "GIT_AUTHOR_NAME=Fixture", "GIT_AUTHOR_EMAIL=fixture@example.org",
                "GIT_COMMITTER_NAME=Fixture", "GIT_COMMITTER_EMAIL=fixture@example.org"]
    data["fixture_git"] = worker(image, {"git": IDENTITY}, identity)["git"]
    if data["fixture_git"]["error"] != "none":
        raise ValueError("Git identity control failed")
    with Path("results/environment.json").open("x") as out:
        json.dump(data, out)
    print(json.dumps(data))
