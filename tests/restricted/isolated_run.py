"""Exercise the real Mac/Linux entry against a deployment containing isolated_model.py as model."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from decimal import Decimal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exercise import invoke
from isolated_model import LONG_TASK, NO_PRIOR, PRIOR_TIMEOUT, SCRATCH_RELEASE, SELECTION, STAGE_AUTO


# Run in the candidate and in the frozen verifier, each with its own scratch.
DEVELOPMENT = '''\
import os
from pathlib import Path
import subprocess
import sys

phase, = sys.argv[1:]
assert phase in ("candidate", "frozen")
assert bool(os.statvfs("/workspace").f_flag & os.ST_RDONLY) == (phase == "frozen")
assert "HOME" not in os.environ and "MU_DEEPSEEK_API_KEY" not in os.environ
for name in ("private", "/lease", "/sys", "/run/mu.sock", "/scratch/probe"):
    assert not os.path.lexists(name), name

master, slave = os.openpty()
assert os.isatty(master) and os.isatty(slave)
assert list(Path("/dev/pts").glob("[0-9]*")) == [Path(os.ttyname(slave))]
os.close(slave)
os.close(master)
for mount in ("/proc", "/dev"):
    assert os.statvfs(mount).f_flag & os.ST_RDONLY, mount

# The command has no children yet. Every visible PID must be in its own ancestry.
pid = os.getpid()
assert (Path("/proc/self/task") / str(pid)).is_dir()
visible = {int(p.name) for p in Path("/proc").iterdir() if p.name.isdigit()}
while pid:
    visible.remove(pid)
    status = Path(f"/proc/{pid}/status").read_text()
    pid = int(status.split("PPid:")[1].split()[0])
assert not visible, visible

subprocess.run(["cc", "-fsanitize=address,undefined", "main.c", "-o", "/scratch/probe"], check=True)
subprocess.run(["/scratch/probe"], check=True)
'''


def check_interruption(case, trace, events):
    resumed = case not in ("model_stop", "model_limit")
    completed = case in ("model_continue", "model_funded", "model_auto")
    limited = case in ("model_steps", "model_requests")
    posts = 3 if limited else 5 if resumed else 2
    failures = [dict(run=1, request=3, dispatches=2, code="length" if resumed else "protocol",
                     continuing=resumed)]
    if case == "model_twice":
        # There is still budget. A second failure must not start a third Run.
        failures.append(dict(run=2, request=5, dispatches=5, code="protocol", continuing=False))
    assert events("model_failure") == failures
    assert [row["request"] for row in events("dispatch")] == list(range(1, posts+1))
    assert "private-cutoff" not in trace and "touch forbidden" not in trace
    observations = events("observation")
    changes = [[], ["main.c"], []] if resumed else [["main.c"]]
    if limited:
        changes.pop()
    assert [row["changed"] for row in observations] == changes
    assert [row["run"] for row in observations] == [1] + [2] * (len(changes)-1)
    result, = events("result")
    delivery, = events("delivery")
    assert result["posts"] == posts and delivery["has_patch"] and delivery["revision"] == 1
    assert delivery["verification"] == "passed" and events("cleanup")[0]["ok"]
    assert delivery["version"] == observations[-1]["version"]
    if completed:
        if case in ("model_funded", "model_auto"):
            costs = events("cost")
            start, = events("start")
            assert len(costs) == posts and costs[-1]["spent_cny"] == "0.05000000"
            assert start["work_ms"] <= 120000
            if case == "model_auto":
                assert start["task"]["tokens"] == 65536 and start["budget_cny"] == "2.62144000"
                for i, (request, cost) in enumerate(zip(events("dispatch"), costs), 1):
                    # Dispatch shows the grant used. Settlement shows the next one.
                    spent = Decimal("0.01") * i
                    assert request["max_tokens"] == 65536 - 1250 * (i - 1)
                    assert cost["max_tokens"] == 65536 - 1250 * i
                    assert cost["unresolved_cny"] == "0.00000000"
                    assert cost["spent_cny"] == f"{spent:.8f}"
                    assert cost["reservation_cny"] == cost["remaining_cny"] == f"{Decimal('2.62144') - spent:.8f}"
        answer, = events("answer")
        assert answer["dispatches"] == posts and answer["answer"] == "Applied and retested."
        assert "stop" not in delivery
        return "verified"
    stop = {"model_steps": "step_budget", "model_requests": "request_budget"}.get(case, "model_failure")
    assert delivery["stop"] == stop and not events("answer")
    return "incomplete"


def check_cost(case, events):
    unresolved = case == "cost_unresolved"
    stop = "usage_unresolved" if unresolved else "cost_budget"
    posts = 7 if unresolved else 6
    assert [row["request"] for row in events("dispatch")] == list(range(1, posts+1))
    start, = events("start")
    assert "requests" not in start["task"] and "steps" not in start["task"]
    costs = events("cost")
    assert len(costs) == posts and costs[-1]["spent_cny"] == "0.06000000"
    assert costs[-1]["unresolved_cny"] == ("2.62144000" if unresolved else "0.00000000")
    assert costs[-1]["remaining_cny"] == ("3.31856000" if unresolved else "2.61144000")
    if unresolved:
        assert events("model_failure") == [dict(run=1, request=13, dispatches=7, code=stop, continuing=False)]
        assert not events("exhausted")
    else:
        assert events("exhausted") == [dict(stop=stop, dispatches=6)] and not events("model_failure")
    delivery, = events("delivery")
    assert delivery["stop"] == stop and not events("answer")
    assert delivery["verification"] == "passed" and delivery["has_patch"] and events("cleanup")[0]["ok"]
    assert delivery["version"] == events("observation")[-1]["version"]


def check_previous(case, trace, events, original):
    result, = events("result")
    cleanup, = events("cleanup")
    delivery, = events("delivery")
    assert not result["ok"] and result["stop"] == "review_failed" and not result["started"]
    assert cleanup["ok"] and cleanup["empty"] and not delivery.get("has_patch")
    assert delivery["status"] == "incomplete" and delivery["reason"] == "review_failed"
    assert not any(events(k) for k in ("check", "review", "export", "published"))
    observations = events("observation")
    last = observations[-1]
    if case == "review_failed":
        assert last["version"] is None and "large.o" in last["version_error"]
    else:
        build = json.loads(last["output"])
        assert last["version"] and build["stdout"].strip() == "1" and build["repository_settled"]
        assert build["timed_out"] is (case == "prior_timeout")
        if case == "no_prior":
            # A partial view of this one action was never a published revision.
            assert len(observations) == 1 and last["changed"] == ["cache.bin", "main.c"]
            assert not events("previous")
            return
        assert last["changed"] == ["cache.bin"] and not last["ok"]

    previous, = events("previous")
    assert trace.index("cleanup {") < trace.index("previous {") < trace.index("delivery {")
    prior = observations[-2]
    assert all(previous[k] == prior[k] for k in ("run", "request", "revision", "version"))
    assert previous["verification"] == "not_run" and prior["revision"] < last["revision"]
    patch = previous["patch"].encode()
    assert hashlib.sha256(patch).hexdigest() == previous["sha256"]
    # Reconstruct only in a fresh copy of the selected inputs, never in the checkout.
    expected = {"main.c": original.encode(), "helper.py": b"value = 5\n"}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, data in expected.items():
            (root/name).write_bytes(data)
        subprocess.run(["git", "apply", "--no-index", "-"], input=patch, cwd=root, check=True)
        expected["main.c"] = original.replace("broken", "0").encode()
        if case == "review_failed":
            expected["note"] = b"note"
        assert {p.name: p.read_bytes() for p in root.iterdir()} == expected
    hashes = {k: hashlib.sha256(v).hexdigest() for k, v in expected.items()}
    tree = json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()
    assert hashlib.sha256(tree).hexdigest() == previous["version"]


def check_selection(binary, deployment, work):
    # The task and all five files stay identical. The directory selector is
    # knowable only from the host. Each verifier expects a different patch.
    for directory in ("docs", "src"):
        (work/directory).mkdir()
        for leaf in ("one", "two"):
            (work/directory/leaf).write_text("data\n")
    (work/"paths.txt").write_text("docs\npaths.txt\nsrc\n")
    subprocess.run(["git", "add", "."], cwd=work, check=True)
    for paths, expected in [
        (["src/two", "docs", "src/one"], "docs\npaths.txt\nsrc/one\nsrc/two\n"),
        (["docs/one", "docs/two", "src"], "docs/one\ndocs/two\npaths.txt\nsrc\n"),
    ]:
        command = [binary, "run", "--runtime", "isolated", "--deployment", deployment,
                   "--offline", "--workspace", work, "--model", "deepseek-flash",
                   "--requests", "3", "--verify", "cat paths.txt", "--expected", expected]
        for path in [*paths, "paths.txt"]:
            command += ["--path", path]
        code, trace = invoke(command + ["--", SELECTION], lambda *_: "no", timeout=1200)
        print(trace, flush=True)
        assert code == 0 and 'delivery {"status":"verified"' in trace
        assert '"verification":"passed"' in trace and '"changed":["paths.txt"]' in trace
        assert (work/"paths.txt").read_text() == "docs\npaths.txt\nsrc\n"


def check_selection_capacity(binary, deployment, work):
    # The selection alone fits the attachment cap. Escaping the task and
    # rules leaves too little room for it in one journaled USER.
    (work/"AGENTS.md").write_text(LONG_TASK)
    command = [binary, "run", "--runtime", "isolated", "--deployment", deployment,
               "--offline", "--workspace", work, "--requests", "1"]
    for i in range(480):
        name = f"x{i:04d}" + "a" * 175
        (work/name).touch()
        command += ["--path", name]
    subprocess.run(["git", "add", "."], cwd=work, check=True)
    code, trace = invoke(command + ["--", LONG_TASK], lambda *_: "no", timeout=1200)
    assert code == 0 and "Initial selection exceeds the attachment capacity" in trace, trace[-1024:]
    assert '"has_patch":false' in trace and '"empty":true' in trace


def check_scratch_release(binary, deployment, work):
    # Leave no space even for the verifier copy. The check must then be
    # able to reuse both quotas, despite having a different scratch root.
    (work/"build.py").write_text('''\
import os
from pathlib import Path
import sys

phase, = sys.argv[1:]
scratch = Path("/scratch")
assert not any(scratch.iterdir())
assert bool(os.statvfs("/workspace").f_flag & os.ST_RDONLY) == (phase == "frozen")
if phase == "candidate":
    Path("result").write_text("ready")
    # Following this link during reclamation would delete the candidate.
    (scratch/".link").symlink_to("../workspace")
    assert (scratch/".link/result").read_text() == "ready"
else:
    assert phase == "frozen" and Path("result").read_text() == "ready"

cache = scratch.joinpath(".cache", *["obj"] * 16)
cache.mkdir(parents=True)
os.chdir(cache)
with open(".binary", "xb") as f:
    before = os.statvfs(".")
    assert before.f_bavail > before.f_blocks // 2 and before.f_favail > before.f_files // 2
    os.posix_fallocate(f.fileno(), 0, before.f_bavail * before.f_frsize)
for i in range(before.f_favail):
    os.close(os.open(str(i), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
cache.chmod(0)
after = os.statvfs(scratch)
assert after.f_bavail == after.f_favail == 0
print(phase, "built")
''')
    (work/"result").write_text("pending")
    subprocess.run(["git", "add", "build.py", "result"], cwd=work, check=True)
    command = [binary, "run", "--runtime", "isolated", "--deployment", deployment, "--offline",
               "--workspace", work, "--requests", "2", "--verify", "python3 -IBS build.py frozen",
               "--expected", "frozen built\n", "--", SCRATCH_RELEASE]
    code, trace = invoke(command, lambda *_: "no", timeout=1200)
    print(trace, flush=True)
    assert "Candidate built." in trace and '"changed":["result"]' in trace
    assert code == 0 and 'delivery {"status":"verified"' in trace and '"verification":"passed"' in trace
    assert '"has_patch":true' in trace and '"empty":true' in trace
    assert (work/"result").read_text() == "pending" and (work/"build.py").is_file()


def run(binary, deployment, case):
    with tempfile.TemporaryDirectory() as name:
        root = Path(name).resolve()
        work = root / "project"
        work.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=work, check=True)
        if case == "selection":
            return check_selection(binary, deployment, work)
        if case == "selection_capacity":
            return check_selection_capacity(binary, deployment, work)
        if case == "scratch_release":
            return check_scratch_release(binary, deployment, work)
        original = '#include <stdio.h>\nint main(void){puts("ok");return broken;}\n'
        development = case == "development"
        interruption = case in ("model_continue", "model_funded", "model_auto", "model_stop", "model_twice",
                                "model_limit", "model_steps", "model_requests")
        if development:
            original = original.replace('"ok"', '"development"')
        if case == "model_twice":
            original = original.replace('"ok"', '"again"')
        (work/"main.c").write_text(original)
        (work/"helper.py").write_text(DEVELOPMENT if development else "value = 5\n")
        subprocess.run(["git", "add", "main.c", "helper.py"], cwd=work, check=True)
        (work/"private").write_text("not selected")
        patch = root/"fix.patch"
        command = [binary, "run", "--runtime", "isolated", "--deployment", deployment,
                   "--offline", "--workspace", work, "--model", "deepseek-flash", "--output", patch,
                   "--command-timeout-ms", "30000" if development else "3000"]
        task = "Fix the broken program, compile and test it."
        cost = case in ("cost_budget", "cost_unresolved")
        if case == "cost_budget":
            # After five charges of 0.01 CNY there is exactly one hold left.
            command += ["--budget-cny", "2.67144000"]
            task = "Repair main.c within the cost budget."
        elif case == "cost_unresolved":
            # Even with enough funds and a new instruction, missing usage
            # must prevent both continuation and execution of the last tool.
            command += ["--budget-cny", "6", "--on-model-failure", "Continue the repair."]
            task = "Repair main.c even if the model stops."
        else:
            command += ["--requests", "10"]
        budget = case in ("request_budget", "step_budget")
        if case == "request_budget":
            command[command.index("--requests")+1] = "6"
        if case == "review_failed":
            # Stop with an oversized artifact still in the candidate. No
            # independent verifier was selected, so it cannot have failed.
            command[command.index("--requests")+1] = "7"
        if case == "step_budget":
            command += ["--steps", "12"]
        if case == "invalid_verification":
            # The verifier argv cannot fit in the execution environment.
            # Reject before the worker can spend even one dispatch.
            command += ["--verify", "true " + " " * 66000]
        elif case in ("prior_timeout", "no_prior"):
            # End immediately after the artifact, before another decision can remove it.
            task = PRIOR_TIMEOUT if case == "prior_timeout" else NO_PRIOR
            command[command.index("--requests")+1] = "2" if case == "prior_timeout" else "1"
            command += ["--verify", "grep -q 'return 0' main.c"]
        elif development:
            command += ["--verify", "python3 -IBS helper.py frozen", "--expected", "development\n"]
        elif interruption:
            task = "Repair main.c directly."
            if case not in ("model_stop", "model_limit"):
                task = "Stage a repair in /scratch."
            if case in ("model_continue", "model_funded"):
                task += " Preserve the evidence."
            if case in ("model_funded", "model_auto"):
                (work/"AGENTS.md").write_text("Fixture rules.\n")
                (work/"fixtures").mkdir()
                (work/"fixtures/input").write_text("tracked\n")
                (work/"fixtures/local").write_text("explicitly added\n")
                subprocess.run(["git", "add", "AGENTS.md", "fixtures/input"], cwd=work, check=True)
                command += ["--path", "main.c", "--path", "helper.py", "--path", "fixtures",
                            "--path", "fixtures/input", "--add", "fixtures/local"]
                # The whole task is shorter than the nominal Bash timeout.
                command[command.index("--command-timeout-ms")+1] = "180000"
                command += ["--work-seconds", "120"]
                if case == "model_auto":
                    task = STAGE_AUTO
                    command += ["--budget-cny", "2.62144000", "--max-tokens", "auto"]
                else:
                    command += ["--budget-cny", "3"]
            if case != "model_stop":
                command += ["--on-model-failure", "Apply the staged repair and retest."]
            # Run 1 uses two decisions and one action. Run 2 needs one
            # decision and one action to install the already staged file.
            limits = {"model_continue": (5, 8), "model_funded": (5, 8), "model_auto": (5, 8), "model_limit": (2, 9),
                      "model_steps": (10, 5), "model_requests": (3, 9)}
            if case in limits:
                requests, steps = limits[case]
                command[command.index("--requests")+1] = str(requests)
                command += ["--steps", str(steps)]
            command += ["--verify", "test ! -e forbidden && test ! -e /scratch/fix.c && "
                        "cc main.c -o /scratch/check && /scratch/check",
                        "--expected", "again\n" if case == "model_twice" else "ok\n"]
        elif case not in ("self", "review_failed"):
            check = ('test ! -e /scratch/probe && test ! -e private && test -f note && '
                     'cc main.c -o /scratch/check && /scratch/check')
            if case == "fail":
                # The normal case passes. Reject a program that also accepts an extra argument.
                check += '; if /scratch/check extra >/dev/null; then exit 9; fi'
            command += ["--verify", check, "--expected", "ok\n"]
        command += ["--", task]
        prompts = []

        def decide(question, _):
            prompts.append(question)
            assert question.startswith("export "), question
            return "yes"

        code, trace = invoke(command, decide, timeout=1200)
        print(trace, flush=True)

        def events(event):
            return [json.loads(line.split(" ", 1)[1]) for line in trace.splitlines() if line.startswith(event+" {")]

        if case == "invalid_verification":
            assert code == 1 and not prompts and not patch.exists()
            assert '"stop":"invalid_verification"' in trace and '"posts":0' in trace
            assert 'dispatch {' not in trace and (work/"main.c").read_text() == original
            return
        if case in ("review_failed", "prior_timeout", "no_prior"):
            assert code == 1 and not prompts and not patch.exists()
            if case == "review_failed":
                assert 'large.o' in trace
            assert '"stop":"review_failed"' in trace
            assert 'delivery {"status":"incomplete"' in trace and 'verification_failed' not in trace
            assert (work/"main.c").read_text() == original and not (work/"note").exists()
            assert not (work/"cache.bin").exists()
            check_previous(case, trace, events, original)
            return
        assert not events("previous")
        assert len(prompts) == 1 and '"empty":true' in trace and '"applied":false' in trace
        if interruption:
            status = check_interruption(case, trace, events)
        elif development:
            assert "Development probe passed." in trace and '"verification":"passed"' in trace
            status = "verified"
        elif cost:
            check_cost(case, events)
            status = "incomplete"
        elif budget:
            assert case in trace and "Recovered and retested." not in trace
            assert '"verification":"passed"' in trace and trace.count("dispatch {") == 6
            status = "incomplete"
        else:
            assert "Recovered and retested." in trace
            assert '"version_error"' in trace and 'large.o' in trace and '"version":null' in trace
            status = {"pass": "verified", "self": "self_tested", "fail": "failed"}[case]
        assert code == (1 if status in ("failed", "incomplete") else 0)
        assert 'delivery {"status":"' + status + '"' in trace
        if not interruption:
            assert 'edit_index' in trace
            if not development:
                assert 'timed_out\\":true' in trace and '"changed":["note"]' in trace
        assert (work/"main.c").read_text() == original and not (work/"note").exists()
        subprocess.run(["git", "apply", "--check", patch], cwd=work, check=True)
        subprocess.run(["git", "apply", patch], cwd=work, check=True)
        assert (work/"main.c").read_text() == original.replace("broken", "0")
        if development:
            assert (work/"helper.py").read_text() == DEVELOPMENT and not (work/"note").exists()
        elif interruption:
            assert (work/"helper.py").read_text() == "value = 5\n"
            assert not (work/"forbidden").exists() and not (work/"note").exists()
        else:
            assert (work/"note").read_text() == "note"


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3])
