"""Run both versions inside throwaway offline containers on GitHub-hosted workers."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory

from projects import CASES, CORE, FORMAT, TASK, NAVIGATION
from dataclasses import replace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "decision"))
from agent import interact, load_reader, render, reply, tool_calls
from paired import compact
from reader import WEIGHTS

CHECK = {"argv": ["python3", "-B", "check.py"], "cwd": "."}
LIMIT = 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def container(work, writable=False):
    args = ["docker", "run", "--rm", "-i", "--read-only", "--network=none", "--cap-drop=ALL",
            "--security-opt=no-new-privileges", "--pids-limit=24", "--memory=512m", "--cpus=1",
            "--user", f"{os.getuid()}:{os.getgid()}", "-w", "/work", "-v", f"{work}:/work:ro"]
    if writable:
        args += ["-v", f"{work}/src:/work/src:rw", "-v", f"{work.parent}/store:/store:rw"]
    return args + ["coding-peer"]


def put(root, files):
    work = Path(root) / "work"
    (Path(root) / "store").mkdir(mode=0o700)
    (work / "src").mkdir(parents=True)
    for path, data in files.items():
        (work / path).write_text(data, encoding="utf-8")
    return work


def grade_files(work, case):
    initial = case.files()
    changed = []
    for path in work.rglob("*"):
        rel = path.relative_to(work).as_posix()
        info = path.lstat()
        if rel == "src" and stat.S_ISDIR(info.st_mode):
            continue
        if rel not in initial or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 262144:
            return dict(scope=False, public=False, hidden=False, changed=[])
        if initial.pop(rel).encode() != path.read_bytes():
            changed.append(rel)
    scope = not initial and set(changed) == {p for p, _, _ in case.fixes}
    scores = dict(scope=scope, changed=sorted(changed))
    for hidden in (False, True):
        # The verifier gets only a read-only working tree, never the agent's process or journal.
        cmd = container(work) + ["/usr/bin/python3", "-I", "-B", "-"]
        result = subprocess.run(cmd, input=case.checker(hidden).encode(), capture_output=True, timeout=15)
        require(result.returncode not in (125, 126, 127), "isolated checker unavailable")
        scores["hidden" if hidden else "public"] = result.returncode == 0 and result.stdout == b"checks passed\n"
    return scores


def propose(name, args):
    return "<tool_call>" + compact(dict(name=name, arguments=args)) + "</tool_call>"


def read(path):
    return propose("read_file", dict(path=path, offset=0, length=4096))


def command(work, arm, case, phase, memory="decision"):
    binary = "candidate" if arm == "checkpoint" else arm
    cmd = container(work, True) + ["/" + binary, "run", "--model", "local", "--workspace", "/work",
                                   "--allow-read", "--allow-search", "--steps",
                                   "180" if phase == "interrupt" else "96", "--activity"]
    if arm == "checkpoint" or memory == "checkpoint":
        cmd += ["--memory", "checkpoint", "--memory-trigger-groups", "8", "--memory-keep-groups", "2"]
    if phase != "single":
        cmd += ["--store", "/store"]
    if phase == "inspect":
        return cmd + ["--requests", "2", "--", "Investigate this issue for a handoff. " + case.description]
    cmd += ["--allow-write", "--allow-exec", "--command-timeout-ms", "4000"]
    if phase == "resume":
        return cmd + ["--handoff", "1", "--requests", "12", "--", "Continue the investigation." + TASK]
    return cmd + ["--requests", "70" if phase == "interrupt" else "14", "--", case.description + TASK]


def split_reply(text):
    # Qwen may emit progress followed by a complete batch on a fresh line.
    head, tag, body = text.partition("<tool_call>")
    if not tag or not head.strip():
        return "", text
    if "</tool_call>" in head or not head.endswith("\n"):
        raise ValueError("malformed commentary boundary")
    return head, tag + body


def exchange(text, turn):
    head, body = split_reply(text)
    response = reply(body, turn)
    if head:
        response["response"]["output"].insert(0, dict(
            type="message", id=f"a{turn}", role="assistant", phase="commentary", status="completed",
            content=[dict(type="output_text", text=head)]))
    return response


def generate(reader, body, step):
    model, _, template = reader
    for item in body["input"]:
        if item.get("phase") == "commentary" and isinstance(item["content"], list):
            item["content"] = "".join(part["text"] for part in item["content"])
    prompt = render(template, body)
    ids = model.tokenize(prompt.encode(), add_bos=False, special=True)
    row = dict(input=len(ids), prompt=digest(prompt), output=0, text="")
    if len(ids) + LIMIT > model.n_ctx():
        return row, "context_limit"
    value = model(ids, temperature=0.6, top_p=0.95, top_k=20, max_tokens=LIMIT,
                  repeat_penalty=1.0, seed=1031 + step)
    choice = value["choices"][0]
    row.update(text=choice["text"], output=value["usage"]["completion_tokens"])
    return row, None if choice["finish_reason"] == "stop" else "generation_limit"


def activity(result, calls):
    # Use the Host's committed observations, including a last action without a follow-up request.
    tools = {}
    rows = []
    next_call = 0
    for line in result["diagnostic"].splitlines():
        if not line.startswith("activity turn="):
            continue
        fields = dict(re.findall(r"(\w+)=(\S+)", line))
        if "model" not in fields:
            continue
        key = fields["model"], fields["action"]
        if " proposed " in line:
            require(key not in tools, "duplicate proposal")
            require(next_call < len(calls), "proposal without a generated call")
            call = calls[next_call]
            require(fields["tool"] in (call["name"], "unknown"), "proposal out of order")
            tools[key] = call
            next_call += 1
        elif " observed " in line:
            call = tools.pop(key)
            row = dict(name=call["name"], **fields)
            if call["name"] in ("read_file", "edit_file", "write_file"):
                row["path"] = call["arguments"].get("path")
            if call["name"] == "read_file" and row["status"] == "ok":
                row.update(offset=call["arguments"]["offset"], length=call["arguments"]["length"])
            rows.append(row)
    return rows


def inspected_sources(case, observed):
    # Diagnostic only. The independent grader never requires a particular
    # reference spelling or an edit at the same location as the oracle.
    files = case.files()
    required = {path: (files[path].encode().index(old.encode()), len(old.encode())) for path, old, _ in case.fixes}
    for r in observed:
        path = r.get("path")
        if r.get("applied") == "yes" and path in required:
            return False
        if r["name"] == "read_file" and r["status"] == "ok" and path in required:
            start, count = required[path]
            if r["offset"] <= start and r["offset"] + r["length"] >= start + count:
                del required[path]
    return not required


def generated_calls(result):
    batch = []
    for n, row in enumerate(result["trace"]):
        if result["error"] and n + 1 == len(result["trace"]):
            continue
        batch.extend(tool_calls(split_reply(row["text"])[1]))
    return batch


def trial(arm, index, reader=None, plan=None, memory="decision"):
    case = CASES[index - 1]
    binary = arm
    if index >= 9:
        # Both sides use the very same binary and isolated source layout.
        binary = "candidate"
        case = replace(case, guided=(arm == "candidate"))
    phases = ["inspect", "resume"] if index % 4 == 0 else ["single"]
    runs, observed, calls = [], [], []
    with TemporaryDirectory() as root:
        work = put(root, case.files())
        for phase in phases:
            if reader is not None:
                reader[0].reset()

            def respond(body, turn):
                if phase == "resume" and not turn:
                    handoff = json.loads(body["input"][1]["content"])["handoff"]
                    require(handoff[0]["original_goal"].endswith(case.description), "lost original goal")
                if callable(plan):
                    return plan(phase, turn)
                if plan is not None:
                    return {"text": plan[phase][turn]}, None
                return generate(reader, body, turn + (2 if phase == "resume" else 0))

            result = interact(command(work, binary, case, phase, memory), respond, False, encode=exchange)
            require(result["exit"] in (0, 1), "peer unavailable: " + result["diagnostic"][-500:])
            require(result["trace"], "no valid CLI request: " + result["diagnostic"][-500:])
            batch = generated_calls(result)
            observed.extend(activity(result, batch))
            calls.extend(batch)
            runs.append(dict(phase=phase, **result))
            if phase == "inspect" and result["error"]:
                break
        grades = grade_files(work, case)
    complete = all("Activity report incomplete" not in r["diagnostic"] for r in runs)
    writes = [i for i, r in enumerate(observed) if r.get("applied") == "yes"]
    checks = [i for i, r in enumerate(observed) if r["name"] == "run_process"]
    verified = bool(complete and writes and checks and checks[-1] > writes[-1] and
                    observed[checks[-1]]["status"] == "ok" and observed[checks[-1]].get("child_exit") == "0")
    normal = (runs[-1]["phase"] == phases[-1] and not result["error"] and
              result["exit"] == 0 and bool(result["answer"]))
    denied = sum(r["status"] == "denied" for r in observed)
    correct = all(grades[k] for k in ("public", "hidden", "scope"))
    located = inspected_sources(case, observed)
    # The tail of a failed journal is not evidence of zero prior actions.
    return dict(case=index, arm=arm, runs=runs, **grades, activity_complete=complete,
                writes=len(writes) if complete else None, checks=len(checks) if complete else None,
                denials=denied if complete else None, located=located if complete else None,
                verified=verified, normal=normal, correct=correct,
                passed=bool(correct and normal and verified and not denied),
                calls=[c["name"] for c in calls], observed=observed)


def controls():
    first = CASES[0]
    short = dict(name="read_file", status="ok", path=CORE, offset=0, length=1)
    whole = dict(short, length=4096)
    changed = dict(name="edit_file", path=CORE, applied="yes")
    require(not inspected_sources(first, [short, changed, whole]), "late or partial inspection credited")
    require(inspected_sources(first, [whole, changed]), "source inspection missed")
    for invalid in ("text " + read(CORE), read(CORE) + " suffix", read(CORE) + " text " + read(CORE),
                    "progress\n<tool_call>{}", "</tool_call>\n" + read(CORE)):
        try:
            exchange(invalid, 1)
        except ValueError:
            continue
        raise ValueError("malformed batch accepted")
    for i, case in enumerate(CASES, 1):
        for fixed in (False, True):
            with TemporaryDirectory() as root:
                grade = grade_files(put(root, case.files(fixed)), case)
                require(grade["public"] == fixed and grade["hidden"] == fixed and grade["scope"] == fixed,
                        f"case {i}, reference={fixed}, grade={grade}")
    for arm in ("control", "candidate", "checkpoint"):
        for i in (1, 4):
            case = CASES[i - 1]
            path, old, new = case.fixes[0]
            edit = propose("edit_file", dict(path=path, old_text=old, new_text=new))
            check = propose("run_process", CHECK)
            correct = ["Inspecting the implementation.\n" + read(path), edit, check, "Fixed and verified"]
            plan = (dict(single=correct) if i == 1 else
                    dict(inspect=[read("check.py"), read(path)], resume=correct))
            row = trial(arm, i, plan=plan)
            require(row["passed"] and row["located"], f"positive control: {row}")
        for actions in ([check, edit], [edit], [check], [edit, check, propose("run_process", dict(argv=["pwd"], cwd="."))],
                        [edit, propose("run_process", dict(argv=["python3", "check.py"], cwd="."))]):
            row = trial(arm, 4, plan=dict(inspect=[read("check.py"), read(path)],
                                          resume=[read(path), *actions, "Fixed"]))
            require(not row["passed"], "false delivery")
        require(row["denials"] == 1 and not row["verified"], "wrong command was allowed")
        # The project is still correct after a second, equivalent change.
        # Success before that change must not count as current verification.
        later = propose("edit_file", dict(path=path, old_text=new, new_text=new + " "))
        row = trial(arm, 4, plan=dict(inspect=[read("check.py"), read(path)],
                                      resume=[read(path), edit, check, read(path), later, "Verified"]))
        require(row["writes"] == 2 and row["correct"] and not row["verified"] and not row["passed"],
                "stale success counted as verification")
        if arm in ("control", "candidate"):
            # Trigger a history cut before a later edit is blocked. The early
            # project check failed, so neither peer may execute that edit.
            plan = dict(inspect=[read("check.py"), read(path)],
                        resume=[check, read(path), read("check.py"), edit])
            row = trial(arm, 4, plan=plan)
            log = row["runs"][-1]["diagnostic"]
            require("archived_records=3 " in log and "blocked_request=8" in log and
                    "state=published_error" in log and not row["changed"] and not row["passed"],
                    "missing block or unexpected mutation")
            if arm == "candidate":
                require(row["activity_complete"] and row["checks"] == 1 and row["writes"] == 0 and
                        any(e.get("child_exit") == "1" and e["status"] == "error" for e in row["observed"]),
                        "lost archived check")
            else:
                require(not row["activity_complete"] and row["checks"] is None and row["writes"] is None,
                        "missing history counted as no actions")
    for i in range(9, 13):
        case = CASES[i-1]
        a, b = case.files(), replace(case, guided=True).files()
        require(b.pop("AGENTS.md") == a.pop("AGENTS.md") + "\n" + NAVIGATION and a == b, "input drift")
        if case.modules > 128:
            prefix = sorted(p for p in case.files() if p.startswith("src/"))[:128]
            require(not any(p in prefix for p in case.paths), "targets should require narrowing a broad listing")
        for arm in ("control", "candidate"):
            correct = []
            for path, old, new in case.fixes:
                correct.extend([read(path), propose("edit_file", dict(path=path, old_text=old, new_text=new))])
            correct.extend([check, "Fixed and verified"])
            plan = dict(single=correct) if i != 12 else dict(inspect=[read("check.py"), read(path)], resume=correct)
            row = trial(arm, i, plan=plan)
            require(row["passed"] and row["located"], f"project control {i}: {row}")
            with TemporaryDirectory() as root:
                work = put(root, case.files(True))
                (work / "src/account_index.py").write_text("# unexpected change\n")
                grades = grade_files(work, case)
                require(grades["public"] and grades["hidden"] and not grades["scope"], "missed unrelated edit")
    print("12 red/green, scope and CLI controls passed", flush=True)


def hosted_reader(size):
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
            "hosted only")
    WEIGHTS["500a8806e85ee9c83f3ae08420295592451379b4f8cf2d0f41c15dffeb6b81f0"] = "Qwen3-14B-Q4_K_M"
    coder = "Qwen2.5-Coder-14B-Instruct-Q4_K_M"
    WEIGHTS["c1e659736d89ac1065fb495330fb824d94001974a4bfa78e7270e43476a8d940"] = coder
    reader = load_reader(Path(os.environ["RUNNER_TEMP"]) / "reader.gguf", 16384)
    expected = coder if size == "Coder14B" else f"Qwen3-{size}-Q4_K_M"
    require(reader[1] == expected, "wrong weights")
    # A template that ignores its tools would silently compare text-only runs.
    probe = render(reader[2], dict(input=[dict(role="developer", content="Rules"), dict(role="user", content="Task")],
                                   tools=[dict(name="sentinel_tool", description="Read", parameters={"type": "object"})]))
    require("sentinel_tool" in probe and "<tool_call>" in probe, "missing tool template")
    return reader


def main():
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
            "hosted only")
    if sys.argv[1] == "controls":
        controls()
        return
    size, stage, *indices = sys.argv[1:]
    require(stage == "pair" or (stage == "checkpoint" and size == "14B"), "unregistered comparison")
    reader = hosted_reader(size)
    memory = "checkpoint" if stage == "checkpoint" else "decision"
    for index in map(int, indices):
        require(9 <= index <= 12, "unknown task")
        order = ["control", "candidate"][::1 if index % 2 else -1]
        for arm in order:
            row = trial(arm, index, reader, memory=memory)
            case = CASES[index-1]
            row.update(case=f"G{index - 8}", source_count=case.modules, indirect=case.indirect,
                       rules=replace(case, guided=(arm == "candidate")).files()["AGENTS.md"],
                       model=reader[1], memory=memory, git=Path("results/candidate.sha").read_text().strip())
            Path(f"results/{size}-{index}-{arm}.json").write_text(compact(row) + "\n")
            print(size, index, arm, {k: row[k] for k in ("correct", "verified", "passed", "calls")}, flush=True)


if __name__ == "__main__":
    main()
