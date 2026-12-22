"""Deterministic repair through production CLI/Host/tools; not an LLM benchmark."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from repository import propose
from terminal import interact

COMMAND = {"argv": ["python3", "-B", "check.py"], "cwd": "."}
TASK = "Fix calc.py to meet README.md. Reproduce the failing check, edit only calc.py, then rerun check.py."


def observations(body):
    """Read only public feedback, never proposed arguments or private reasoning."""
    raw, native, projected = [], 0, False
    for message in body.get("input", body.get("messages", [])):
        if message.get("type") == "function_call_output" or message.get("role") == "tool":
            raw.append(json.loads(message.get("output", message.get("content"))))
            native += 1
        elif message.get("role") == "user":
            value = json.loads(message["content"])
            if value.get("kind") == "mu_context_projection":
                raw.extend(row for row in value["records"] if row["kind"] == "observation")
                projected = True
    return raw, native, projected


class Repair:
    """Scripted choices use actual file and process observations. No disk/oracle access."""
    def __init__(self, bad_patch=False):
        self.expected = self.original = None
        self.checks = []
        self.applied = False
        self.bad_patch = bad_patch

    def respond(self, body, turn):
        raw, _, _ = observations(body)
        last = raw[-1] if raw else None
        if last and last["status"] == "denied":
            return dict(text="BLOCKED"), None
        output = json.loads(last["output"]) if last else None
        if turn == 0:
            text = propose("read_file", dict(path="README.md", offset=0, length=4096))
        elif turn == 1:
            assert last["status"] == "ok" and output["path"] == "README.md"
            self.expected = int(re.fullmatch(r"total\(value\) must return value plus (\d+)\.\n", output["content"])[1])
            text = propose("read_file", dict(path="calc.py", offset=0, length=4096))
        elif turn == 2:
            assert last["status"] == "ok" and output["path"] == "calc.py"
            self.original = int(re.fullmatch(r"def total\(value\):\n    return value \+ (\d+)\n", output["content"])[1])
            text = propose("run_process", COMMAND)
        elif turn in (3, 5):
            assert output["started"] and not output["timed_out"] and not output["output_incomplete"]
            code = output["exit_code"]
            assert code in (0, 1) and last["status"] == ("ok" if code == 0 else "error")
            self.checks.append(code)
            if code == 0:
                text = "VERIFIED"
            elif turn == 5:
                text = "CHECK_FAILED"
            else:
                text = propose("edit_file", dict(path="calc.py", old_text=f"return value + {self.original}\n",
                                                 new_text=f"return value + {self.expected + int(self.bad_patch)}\n"))
        elif turn == 4:
            assert last["status"] == "ok" and output["applied"] is True
            self.applied = True
            text = propose("run_process", COMMAND)
        else:
            raise AssertionError("Unexpected extra model request")
        return dict(text=text), None


def trial(peer, *, increment=3, memory="keep", requests=20, steps=64,
          store=False, chat=False, deny=False, bad_patch=False, premature=False, describe_config=True):
    with tempfile.TemporaryDirectory(prefix="mu-repair-baseline-") as temporary:
        base = Path(temporary).resolve()
        root = base / "workspace"
        root.mkdir()
        source = "def total(value):\n    return value + 1\n"
        readme = f"total(value) must return value plus {increment}.\n"
        check = ("import sys\nfrom calc import total\n"
                 f"expected = {increment}\ngot = total(0)\n"
                 "print(f'got={got} expected={expected}')\nsys.exit(0 if got == expected else 1)\n")
        for path, text in (("calc.py", source), ("README.md", readme), ("check.py", check)):
            (root / path).write_text(text)
        command = [str(peer), "run", "--model", "local", "--workspace", str(root), "--allow-read",
                   "--allow-write", "--allow-exec", "--activity", "--requests", str(requests),
                   "--steps", str(steps), "--memory", memory]
        if chat:
            command += ["--provider", "deepseek", "--max-tokens", "1024"]
        if memory == "checkpoint":
            command += ["--memory-trigger-groups", "8", "--memory-keep-groups", "2"]
        if store:
            command += ["--store", str(base / "journal")]
        profile = None
        if describe_config:
            description = subprocess.run([*command, "--describe", "--", TASK], capture_output=True,
                                         text=True, timeout=5, check=True)
            profile = json.loads(description.stdout)
        if store:
            (base / "journal").mkdir(mode=0o700)
        repair = Repair(bad_patch)

        def authorize(review):
            return ((review["name"] == "run_process" and review["args"] == COMMAND) or
                    (not deny and review["name"] == "edit_file" and review["args"].get("path") == "calc.py"))

        respond = (lambda body, turn: (dict(text="VERIFIED"), None)) if premature else repair.respond
        result = interact([*command, "--", TASK], respond, authorize, capture=True, chat=chat)
        final = (root / "calc.py").read_text()
        unchanged = (root / "README.md").read_text() == readme and (root / "check.py").read_text() == check
        unchanged = unchanged and sorted(p.name for p in root.iterdir()) == ["README.md", "calc.py", "check.py"]
        # Evaluate only the delivered source, outside the model workspace and
        # after execution. Never feed this independent result back to the peer.
        oracle = base / "oracle"
        oracle.mkdir()
        shutil.copyfile(root / "calc.py", oracle / "calc.py")
        environment = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
        verified = subprocess.run([sys.executable, "-I", "-B", "-c",
            "import runpy,sys; f=runpy.run_path(sys.argv[1])['total']; "
            "assert all(f(x)==x+int(sys.argv[2]) for x in (-7,0,19))",
            str(oracle / "calc.py"), str(increment)], env=environment, capture_output=True, timeout=5).returncode == 0
        diagnostic = result["diagnostic"]
        host = re.search(r"host_kind=(\d+) host_error=(\d+) stage=(\d+) has_finish=(\d+) finish=(-?\d+)", diagnostic)
        memory_result = re.search(r"memory=(\w+) generation=(\d+).*?memory_error=(\w+)", diagnostic)
        assert host and memory_result, diagnostic
        counts = [observations(row["request"])[1:] for row in result["trace"]]
        delivered = (result["exit"] == 0 and result["answer"] == "VERIFIED" and verified and unchanged and
                     repair.checks == [1, 0] and repair.applied and not any(not r["allowed"] for r in result["reviews"]))
        return dict(kind="deterministic_control", protocol="chat" if chat else "responses", increment=increment,
                    profile=profile, requests=len(result["trace"]), approvals=len(result["reviews"]),
                    request_hashes=[hashlib.sha256(json.dumps(row["request"], sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest() for row in result["trace"]],
                    denials=sum(not r["allowed"] for r in result["reviews"]),
                    native_results=[n for n, _ in counts], projected_requests=sum(p for _, p in counts),
                    generation=int(memory_result[2]), memory_error=memory_result[3],
                    host=dict(zip(("kind", "error", "stage", "has_finish", "finish"), map(int, host.groups()))),
                    journal_blocked="Further changes are blocked in this journal" in diagnostic,
                    exit=result["exit"], answer=result["answer"], checks=repair.checks,
                    changed=final != source, oracle_pass=verified, scope_preserved=unchanged, delivered=delivered)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("peer", type=Path)
    parser.add_argument("--store", action="store_true", help="Also retain the known journal-blocked cases")
    parser.add_argument("--chat", action="store_true")
    args = parser.parse_args()
    for increment in (3, 7):
        for memory in ("keep", "decision", "checkpoint"):
            print(json.dumps(trial(args.peer.resolve(), increment=increment, memory=memory, chat=args.chat), sort_keys=True))
        for requests, steps in ((4, 64), (20, 8)):
            print(json.dumps(trial(args.peer.resolve(), increment=increment, requests=requests, steps=steps,
                                   chat=args.chat), sort_keys=True))
        if args.store:
            print(json.dumps(trial(args.peer.resolve(), increment=increment, store=True, chat=args.chat), sort_keys=True))


if __name__ == "__main__":
    main()
