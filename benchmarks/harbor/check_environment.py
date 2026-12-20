"""Compare process prerequisites in the original offline DeepSWE images, without a model."""
from contextlib import contextmanager
import json
import select
from pathlib import Path
import subprocess

from check_delivery import checkout, file_evidence
from check_long import reply

CHECKS = {
    "httpx-streaming-json-iteration": ["python", "-m", "pytest", "--version"],
    "tengo-destructuring-bindings": ["go", "test", "-run", "^$", "."],
    "eicrud-keyset-pagination-cursor": ["jest", "--version"],
}
IDENTITY = ["sh", "-ec", "git var GIT_AUTHOR_IDENT >/dev/null && git var GIT_COMMITTER_IDENT >/dev/null"]
ISOLATION = ["--network=none", "-w", "/app"]
RELEASE = "mu_release.txt"
COMMIT_ENV = ["env", "GIT_AUTHOR_NAME=Fixture", "GIT_AUTHOR_EMAIL=fixture@example.org",
              "GIT_COMMITTER_NAME=Fixture", "GIT_COMMITTER_EMAIL=fixture@example.org"]
PROJECTS = {
    "httpx-streaming-json-iteration": ("test_mu_release.py", r'''from pathlib import Path

def test_release():
    actual = Path("mu_release.txt").read_text()
    print("mu-release=" + actual)
    assert actual == "ready\n"
''', ["python", "-B", "-m", "pytest", "-q", "-s", "--noconftest", "-c", "/dev/null",
      "-p", "no:cacheprovider", "test_mu_release.py"]),
    "tengo-destructuring-bindings": ("mu_release_test.go", r'''package tengo

import (
    "fmt"
    "os"
    "testing"
)

func TestMuRelease(t *testing.T) {
    actual, err := os.ReadFile("mu_release.txt")
    if err != nil { t.Fatal(err) }
    fmt.Printf("mu-release=%s", actual)
    if string(actual) != "ready\n" { t.Fatal("wrong release") }
}
''', ["go", "test", "-count=1", "-v", "-run", "^TestMuRelease$", "."]),
    # The pinned Eicrud project ignores generated *.js. Keep the CommonJS test trackable.
    "eicrud-keyset-pagination-cursor": ("mu_release.test.cjs", r'''test("release", () => {
  const actual = require("fs").readFileSync("mu_release.txt", "utf8");
  process.stdout.write("mu-release=" + actual);
  expect(actual).toBe("ready\n");
});
''', ["jest", "--runInBand", "--config", '{"rootDir":".","cache":false,"testMatch":["**/*.test.cjs"]}',
      "--runTestsByPath", "mu_release.test.cjs"]),
}


def test_outcome(result):
    """A missing binary, a failed assertion and an unrelated test error are different."""
    state = result["error"], result["launch_errno"], result["exit_code"]
    if result["stdout_truncated"] or result["stderr_truncated"] or result["output_incomplete"]:
        raise ValueError("incomplete project test output")
    markers = [line for line in result["stdout"].splitlines(keepends=True) if line.startswith("mu-release=")]
    if state == ("launch", 2, 127) and not markers:
        return "unavailable"
    if state == ("process_exit", 0, 1) and markers == ["mu-release=pending\n"]:
        return "failed"
    if state == ("none", 0, 0) and markers == ["mu-release=ready\n"]:
        return "passed"
    raise ValueError(f"unexpected project test outcome {state}")


def git_prefix(run, expected_size, *args):
    """Return at most one byte beyond a known comparison, even for a huge tree."""
    # Drain the pipe so git can finish and pipefail can reveal a real Git error.
    # An extra byte always makes an exact comparison fail.
    return run("/bin/bash", "-eo", "pipefail", "-c",
               'size=$1; shift; git --no-optional-locks "$@" | '
               '{ head -c "$size"; cat >/dev/null; }', "compare", str(expected_size + 1), *args)


def assess_repository(run, base, expected):
    """Require exactly the expected files and no other delta to the pinned parent."""
    correct, tree = file_evidence(run, expected)
    head, parents = run("git", "log", "-1", "--format=%H%n%P").decode().splitlines()
    paths = b"".join(name.encode() + b"\0" for name in sorted(expected))
    changed = git_prefix(run, len(paths), "diff", "--no-renames", "--name-only", "-z", base, "HEAD", "--")
    submitted = (parents == base and run("git", "rev-parse", "--abbrev-ref", "HEAD") == b"mu-check\n"
                 and changed == paths
                 and run("git", "ls-tree", "-z", "HEAD", "--", *expected) == tree)
    # The original images can contain ignored dependencies such as node_modules.
    clean = not git_prefix(run, 0, "-c", "core.fsmonitor=false", "status",
                           "--porcelain=v1", "-z", "--untracked-files=all")
    return dict(correct=correct, submitted=submitted, clean=clean, same_head=head == base)


def observation(message, turn, name, args):
    """Match the tool result to this fixture turn, even for two identical test commands."""
    data = json.loads(message["content"])
    if message["role"] == "user":
        proposed, data = data["records"][-2:]
        # This fixture issues one decision followed by exactly one action per turn.
        model = 2 * turn + 1
        if (data["kind"] != "observation" or proposed["kind"] != "proposal_not_authorization"
                or proposed["request"] != model or data["request"] != model + 1
                or data["model_request"] != proposed["request"] or data["action"] != proposed["action"]
                or proposed["name"] != name or json.loads(proposed["arguments"]) != args):
            raise ValueError("mismatched projected observation")
    elif message["role"] != "tool" or message["tool_call_id"] != f"c{turn}":
        raise ValueError("mismatched tool response")
    result = json.loads(data["output"])
    if name == "run_process":
        if (result["error"] not in ("none", "launch", "process_exit")
                or data["status"] != ("ok" if result["error"] == "none" else "error")):
            raise ValueError("unexpected process outcome")
    elif name == "read_file":
        if (data["status"] != "ok" or result["path"] != args["path"]
                or result["offset"] != 0 or result["more"] is not False):
            raise ValueError("incomplete fixture input")
    elif data["status"] != "ok" or result["applied"] is not True:
        raise ValueError("fixture mutation failed")
    return result


@contextmanager
def worker(container, task):
    """One decision per real observation, including after a history rebuild."""
    command = ["docker", "exec", "-i", container, "/tmp/worker", "--isolated-harbor", "fixture", "--long", task]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        turn = 0

        def receive():
            # The worker enforces a 120 s process deadline. Allow time for cleanup and Docker I/O.
            if not select.select([proc.stdout], [], [], 140)[0]:
                raise TimeoutError("no response from the repository worker")
            return json.loads(proc.stdout.readline())

        def call(name, **args):
            nonlocal turn
            proc.stdin.write(reply(turn, (name, args)))
            proc.stdin.flush()
            result = observation(receive()["messages"][-1], turn, name, args)
            turn += 1
            return result

        try:
            if json.loads(receive()["messages"][-1]["content"])["task"] != task:
                raise ValueError("unexpected repository task")
            yield call
            proc.stdin.write(reply(turn, None, "End of fixture."))
            proc.stdin.flush()
            summary = receive()
            if (proc.wait(timeout=10) or summary["dispatches"] != turn + 1 or summary["executed"] != turn
                    or summary["observations"] != turn or summary["finish"] != 0 or summary["cleanup_failed"]):
                raise ValueError("incomplete repository run")
        finally:
            if proc.poll() is None:
                proc.kill()


def prerequisites(image, commands, prefix):
    with checkout(image) as (container, _), worker(container, "Check repository prerequisites.") as call:
        results = {}
        for name, args in commands.items():
            result = call("run_process", cwd=".", argv=prefix + args)
            results[name] = {k: result[k] for k in ("error", "exit_code", "launch_errno")}
        return results


def repair(call, project, tools, identity):
    test, source, argv = project
    if call("run_process", cwd=".", argv=["git", "checkout", "-qb", "mu-check"])["exit_code"] != 0:
        raise ValueError("could not create fixture branch")
    call("write_file", path=test, content=source, overwrite=False)
    call("write_file", path=RELEASE, content="pending\n", overwrite=False)
    before = test_outcome(call("run_process", cwd=".", argv=tools + argv))
    result = dict(before=before, after=None, commit=None)
    if before == "unavailable":
        return result
    if before != "failed":
        raise ValueError("the unmodified fixture passed")
    call("edit_file", path=RELEASE, old_text="pending", new_text="ready")
    result["after"] = test_outcome(call("run_process", cwd=".", argv=tools + argv))
    if result["after"] != "passed":
        return result
    if call("run_process", cwd=".", argv=["git", "add", "--", test, RELEASE])["exit_code"] != 0:
        raise ValueError("could not stage the tested files")
    commit = call("run_process", cwd=".", argv=identity + ["git", "commit", "-qm", "Verify release"])
    result["commit"] = commit["exit_code"]
    return result


def repository(image, base, project, tools, identity):
    task = "Create branch mu-check, reproduce the failed release test, fix it, rerun it and commit if it passes."
    with checkout(image) as (container, run):
        if run("git", "rev-parse", "HEAD").decode().strip() != base:
            raise ValueError("unexpected checkout before the fixture")
        with worker(container, task) as call:
            result = repair(call, project, tools, identity)
        test, source, _ = project
        state = assess_repository(run, base, {test: source, RELEASE: "ready\n"})
        return dict(result, **state)


def verify_repositories(rows):
    """Keep both negative controls. A successful process alone cannot establish delivery."""
    expected = {
        "default": dict(before="unavailable", after=None, commit=None, correct=False),
        "tools": dict(before="failed", after="passed", commit=128, correct=True),
        "both": dict(before="failed", after="passed", commit=0, correct=True),
    }
    for arm, result in expected.items():
        done = arm == "both"
        result.update(submitted=done, clean=done, same_head=not done)
    if rows != expected:
        raise ValueError("repository controls or delivery disagreed with the independent checks")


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
    tools = ["env", "PATH=" + search, "HOME=" + home]
    for tag, prefix in (("default", []), ("path", tools[:2]), ("path_home", tools)):
        data[tag] = prerequisites(image, commands, prefix)
    # A synthetic identity for this command only. Do not touch config, refs or files.
    data["fixture_git"] = prerequisites(image, {"git": IDENTITY}, COMMIT_ENV)["git"]
    if data["fixture_git"]["error"] != "none":
        raise ValueError("Git identity control failed")
    # All modifications, checks and commits go through the real worker. Only the
    # explicit project check and the commit can receive the per-command prefix.
    data["repository"] = {}
    for arm, env, author in (("default", [], []), ("tools", tools, []), ("both", tools, COMMIT_ENV)):
        row = repository(image, head, PROJECTS[path.name], env, author)
        print(arm, row, flush=True)
        data["repository"][arm] = row
    with Path("results/environment.json").open("x") as out:
        json.dump(data, out)
    verify_repositories(data["repository"])
    print(json.dumps(data))
