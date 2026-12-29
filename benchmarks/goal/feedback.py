#!/usr/bin/python3 -IB
"""Change just one observed file in two fresh, offline A submissions."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def arguments():
    if __file__ == "/job" and Path("/suite").is_file() and os.getuid() == 1000:
        root = Path("/src")
        output = Path("/tmp/build")
        subprocess.run(["cmake", "-S", root, "-B", output, "-DCMAKE_BUILD_TYPE=Release",
                        *("-DMU_BUILD_" + x + "=ON" for x in ("TUI", "STORE", "CODEX", "ANTHROPIC",
                                                             "KIMI", "GLM", "DEEPSEEK", "DOUBAO", "GEMINI"))],
                       check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["cmake", "--build", output, "--target", "decision_peer", "--parallel", "4"],
                       stdout=subprocess.DEVNULL, check=True)
        return root, output / "decision_peer"
    return Path(__file__).resolve().parents[2], Path(sys.argv[1]).resolve()


def check(source, peer):
    sys.path.insert(0, str(source / "benchmarks/decision"))
    from environment_pair import HEADER, USER, TASK, history, propose, fixture, approved, interact

    expected = USER + (source / HEADER).read_text()
    before = USER + (source / "tests/coding/fixtures/check-a5a4389.h").read_text()
    edits = dict(path=HEADER, edits=[
        dict(old_text="#ifdef __APPLE__", new_text="#ifndef MU_TEST_TMP\n#ifdef __APPLE__"),
        dict(old_text="#endif\n\n/* Unlike", new_text="#endif\n#endif\n\n/* Unlike")])
    read = dict(path=HEADER, offset=0, length=2048)
    assert before != expected and approved(dict(name="apply_edits", args=edits), before, expected)

    def decide(body, turn):
        _, raw, native = history(body)
        if turn == 0:
            proposal = propose("read_file", read)
        else:
            last = (raw + native)[-1]
            assert last["status"] == "ok"
            output = json.loads(last["output"])
            if output.get("applied") and output.get("durability_confirmed"):
                proposal = propose("read_file", read)
            elif output.get("content") == before:
                proposal = propose("apply_edits", edits)
            else:
                assert output["content"] == expected
                proposal = "Checked the complete header."
        return dict(completion=fixture(proposal, turn + 1)), None

    results = []
    for initial in (before, expected):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "tests").mkdir()
            path = root / HEADER
            path.write_text(initial)
            identity = path.stat()
            command = [peer, "run", "--provider", "deepseek", "--model", "local", "--max-tokens", "65536", "--allow-read",
                       "--allow-write", "--workspace", root, "--steps", "12", "--requests", "4", "--", TASK]
            actual = interact(command, decide, lambda req: approved(req, initial, expected), chat=True)
            assert not actual["error"] and actual["exit"] == 0 and path.read_bytes() == expected.encode()
            calls, grants = len(actual["trace"]), len(actual["reviews"])
            if initial == before:
                assert calls == 4 and grants == 1
            else:
                assert calls == 2 and grants == 0
                assert identity.st_ino == path.stat().st_ino and identity.st_mtime_ns == path.stat().st_mtime_ns
            results.append(dict(input_sha256=hashlib.sha256(initial.encode()).hexdigest(),
                                calls=calls, approvals=grants, output_sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    print("FEEDBACK", json.dumps(dict(peer_sha256=hashlib.sha256(peer.read_bytes()).hexdigest(), cases=results)))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    check(*arguments())
