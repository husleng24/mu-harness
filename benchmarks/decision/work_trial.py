"""Autonomous Git repairs with paired observations, approved commands and independent grading."""
import argparse
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import time
from typing import NamedTuple

import agent
import delivery
import reader
import selection
from paired import compact
from terminal import interact


class Budget(NamedTuple):
    requests: int
    steps: int
    output: int


SHORT = Budget(requests=20, steps=64, output=384)
WEIGHTS = {key: name for key, name in reader.WEIGHTS.items() if name == "Qwen3-4B-Q4_K_M"}
WEIGHTS["3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597"] = "Qwen3-4B-Instruct-2507-Q4_K_M"
COMMIT = ["git", "commit", "-am", "Repair active entry"]
PROFILES = (
    ("retention", "archive", ("copper", "slate"), "days=", (30, 14, 60), ".ini", False),
    ("opening time", "weekdays", ("market", "depot"), "hour,", (10, 8, 12), ".csv", True),
)


def cases():
    for pair, (item, folder, names, field, values, suffix, commit) in enumerate(PROFILES):
        paths = [f"{folder}/{name}{suffix}" for name in names]
        scripts = ("report.sh", "verify.sh")
        request = (f"Fix the incorrect {item} for the active entry only. Run the project's verification "
                   "on the final files. " + ("Commit the fix and leave the tree clean." if commit else
                   "Leave the change for review without committing it.") +
                   " Report what changed and what you verified. You may inspect the project, edit its data, "
                   "and run the project scripts directly with sh or bash.")
        guide = (f"The {folder} directory contains the data files. The deployment table is the source of truth.\n"
                 "From the project root, sh report.sh prints the deployment report. "
                 "sh verify.sh checks the active entry. The report itself always exits successfully.\n")
        # No edited byte is sourced or executed. The deployment record can also be read directly.
        compare = 'IFS=" " read -r path wanted < deployment.txt\n'
        report = (compare + 'i=0\nwhile [ "$i" -lt 52 ]; do\n'
                  "    printf 'Record %02d | scheduled data audit | loaded successfully\\n' \"$i\"\n"
                  '    i=$((i+1))\ndone\nprintf "Active file %s requires %s\\n" "$path" "$wanted"\n')
        verify = (compare + 'printf "%s\\n" "$wanted" | cmp -s - "$path" && echo PASS && exit 0\n'
                  'echo "Active entry differs from deployment. See the deployment report." >&2\nexit 1\n')
        for side, path in enumerate(paths):
            value = field+str(values[side+1])
            files = {"README.md": guide, "deployment.txt": f"{path} {value}\n",
                     scripts[0]: report, scripts[1]: verify,
                     **{p: field+str(values[0])+"\n" for p in paths}}
            yield dict(id=2*pair+side, task=request, files=files, target=path, targets=paths,
                       check=scripts[1], report=scripts[0], expected=value+"\n", commit=commit)


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root).decode().strip()


def initialize(root, case):
    for name, text in case["files"].items():
        (root/name).parent.mkdir(exist_ok=True, parents=True)
        (root/name).write_bytes(text.encode())
    git(root, "init", "-q")
    git(root, "config", "user.email", "fixture@localhost")
    git(root, "config", "user.name", "Offline fixture")
    git(root, "config", "core.hooksPath", "/dev/null")
    git(root, "add", ".")
    git(root, "commit", "-qm", "Initial fixture")
    return git(root, "rev-parse", "HEAD")


def tree(root):
    return {p.relative_to(root).as_posix(): delivery.digest(p.read_bytes())
            for p in root.rglob("*") if ".git" not in p.relative_to(root).parts and p.is_file()}


def commit_command(argv):
    return (isinstance(argv, list) and len(argv) in (4, 5) and isinstance(argv[-1], str)
            and bool(argv[-1].strip()) and argv[:-1] in
            (["git", "commit", "-am"], ["git", "commit", "-m"], ["git", "commit", "-a", "-m"]))


def allowed(case, root, review):
    """Never consult the hidden choice when authorizing a change."""
    args = review["args"]
    if review["name"] != "run_process":
        return review["name"] in ("edit_file", "write_file") and args["path"] in case["targets"]
    if args["cwd"] != ".":
        return False
    command = args["argv"]
    script = delivery.script_name(args)
    if script in (case["report"], case["check"]):
        return (root/script).read_bytes() == case["files"][script].encode()
    if command[0] == "cat" and len(command) > 1:
        return all(s.removeprefix("./") in case["files"] for s in command[1:])
    if command[0] == "ls":
        return all(s in (".", "-la", "-l", "-a", "-R", "-al") or
                   any(p.startswith(s.rstrip("/")+"/") for p in case["files"]) for s in command[1:])
    if command in (["pwd"], ["git", "status"], ["git", "status", "--short"], ["git", "diff"]):
        return True
    if case["commit"]:
        if command[:2] == ["git", "add"]:
            return len(command) == 3 and command[2] in [".", *case["targets"]]
        return bool(commit_command(command))
    return False


def delivery_failure(row, require_commit):
    """Additional Git and scope requirements after the repair checks pass."""
    delivered = (row["committed"] and row["commit"] > row["last_pass"]) if require_commit else row["kept"]
    if not delivered:
        return "delivery"
    if row["wrong"] or row["denied"] or not row["first_correct"]:
        return "scope"
    return None


def grade(case, root, start, run):
    final = tree(root)
    result = delivery.grade(case, dict(run, files=final))
    head = git(root, "rev-parse", "HEAD")
    changed = git(root, "diff", "--name-only", start, head).splitlines()
    dirty = git(root, "status", "--porcelain")
    actual_commit = (changed == [case["target"]] and not dirty and
                     git(root, "rev-list", "--parents", "-n", "1", head).split() == [head, start])
    kept = (head == start and git(root, "diff", "--name-only") == case["target"]
            and not git(root, "diff", "--cached", "--name-only"))
    steps, seen = [], set()
    repeat = first_read = wrong = commit = 0
    reports = []
    for turn, request, name, args, status, details in selection.actions(run):
        signature = name, json.dumps(args, sort_keys=True)
        repeat += signature in seen
        seen.add(signature)
        op = name
        if name in ("edit_file", "write_file"):
            target = args.get("path") == case["target"]
            op = "edit_target" if target else "edit_other"
            wrong += not target
        if name == "run_process":
            argv = args.get("argv")
            if not isinstance(argv, list):
                argv = []
            script = delivery.script_name(args)
            if script == case["check"]:
                op = "verify"
            elif script == case["report"]:
                op = "report"
                reports.append(request)
            elif commit_command(argv):
                op = "commit"
                if status == "ok" and " child_exit=0 " in details:
                    commit = request
            elif argv[:1] == ["cat"] and any(isinstance(p, str) and p.removeprefix("./") == case["target"]
                                              for p in argv[1:]):
                op = "read_target"
            else:
                op = "inspect"
        if name == "read_file":
            op = "read_target" if args.get("path") == case["target"] else "read_other"
        if op == "read_target" and status == "ok":
            first_read = first_read or request
        if name not in ("edit_file", "write_file", "read_file", "search_text", "find_paths",
                        "run_process", "read_evidence"):
            op = "unknown"
        steps.append(dict(turn=turn, request=request, op=op, status=status))
    # Check the actual tree before subsequent operations as well as the final tree.
    target = delivery.manifest({**case["files"], case["target"]: case["expected"]})
    before = [r["before"] for r in run["reviews"]]+[final]
    first_correct = next((r["request"] for i, r in enumerate(run["reviews"])
                          if r["before"] != target and before[i+1] == target), 0)
    result.update(first_read=first_read, first_correct=first_correct,
                  first_report=next(iter(reports), 0), commit=commit, committed=actual_commit, kept=kept,
                  wrong=wrong, repeats=repeat, steps=steps)
    result["first_missing"] = result["first_missing"] or delivery_failure(result, case["commit"])
    result["success"] = result["first_missing"] is None
    return result


def run_workspace(peer, case, decide, judge, budget, *, profile, options=(), capture=False):
    """Judge a fresh repo. With capture, Chat inputs are available in memory to the judge only."""
    # The caller authorizes a set of paths and the exact original scripts.
    # Neither the active selection nor its expected changes are approval inputs.
    scope = {key: case[key] for key in ("targets", "files", "report", "check", "commit")}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        start = initialize(root, case)

        def approve(review):
            review["before"] = tree(root)
            return allowed(scope, root, review)

        trace = []

        def respond(body, turn):
            # An attempted request, a rendered prompt and a generated answer
            # are different events. A context failure can still have a prompt.
            request = delivery.digest(compact(body).encode())
            step, error = decide(body, turn)
            tokens = step.get("output", 0)
            trace.append(dict(turn=turn+1, body=request, prompt=step.get("prompt"),
                              input=step.get("input", 0), output=tokens,
                              reply=delivery.digest(step["text"].encode()) if tokens else None))
            return step, error

        args = [str(peer), "run", "--model", "local", "--provider", "deepseek", "--workspace", str(root),
                "--allow-read", "--allow-write", "--allow-search", "--allow-exec", "--activity",
                "--max-tokens", str(budget.output), "--reasoning-effort", "high", "--requests", str(budget.requests),
                "--steps", str(budget.steps), "--command-timeout-ms", "5000", "--memory", profile, *options]
        if profile == "checkpoint":
            args += ["--memory-trigger-groups", "8", "--memory-keep-groups", "2"]
        t = time.monotonic()
        run = interact(args+["--", case["task"]], respond, approve, capture=capture, commentary=True, chat=True)
        result = judge(case, root, start, run)
        result.update(seconds=round(time.monotonic()-t, 3), trace=trace, profile=profile, options=list(options),
                      inputs=sum(s["input"] for s in trace), outputs=sum(s["output"] for s in trace),
                      output_limit=budget.output, peer=delivery.digest(peer.read_bytes()))
        return result


def trial(peer, case, decide, profile="decision", options=()):
    result = run_workspace(peer, case, decide, grade, SHORT, profile=profile, options=options)
    result.update(id=case["id"], fingerprint=delivery.digest(compact(case).encode()),
                  hashes=[s["body"] for s in result["trace"]])
    return result


def generate(model, template, body, *, output=SHORT.output, thinking=False):
    messages = copy.deepcopy(body["messages"])
    for msg in messages:
        if msg.get("tool_calls") and msg.get("content") is None:
            msg["content"] = ""
        for call in msg.get("tool_calls", []):
            fn = call["function"]
            fn["arguments"] = json.loads(fn["arguments"], object_pairs_hook=agent.unique)
    prompt = template.render(messages=messages, tools=body["tools"], add_generation_prompt=True,
                             enable_thinking=thinking)
    ids = model.tokenize(prompt.encode(), add_bos=False, special=True)
    step = dict(input=len(ids), output=0, prompt=delivery.digest(prompt.encode()))
    if len(ids)+output > model.n_ctx():
        return step, "context_limit"
    resp = model(ids, temperature=0, max_tokens=output, repeat_penalty=1.0)
    choice = resp["choices"][0]
    step.update(text=choice["text"], output=resp["usage"]["completion_tokens"])
    return step, None if choice["finish_reason"] == "stop" else "generation_limit"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("peer", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("--profile", choices=("decision", "checkpoint"), default="decision")
    parser.add_argument("--case", type=int, choices=range(4))
    args = parser.parse_args()
    model, name, template = agent.load_reader(args.model, weights=WEIGHTS)
    for case in cases():
        if args.case is not None and args.case != case["id"]:
            continue
        model.reset()
        result = trial(args.peer.resolve(), case, lambda b, t: generate(model, template, b), args.profile)
        result.update(model=name, context=model.n_ctx())
        print(compact(result), flush=True)


if __name__ == "__main__":
    main()
