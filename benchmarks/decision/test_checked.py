"""Exercise checked process receipts through a real run, its approvals and Store."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import json
from pathlib import Path
from queue import Queue
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"app/runtime"))
from check_channel import confirm
from chat_budget import history
from repository import propose
from terminal import interact
from workspace import evidence


BASH = ["/bin/bash", "--noprofile", "--norc", "-o", "pipefail", "-c", "--"]
CHECK = """echo '{"checked":true}'
for f in A B; do
    if [[ $(<spec) == "$f" && $(<"$f") != $'user line\\nready' ]]; then
        echo "repair=$f" >&2
        exit 7
    fi
done
echo PASS"""
CONTROL = "echo control"
MARKER = "echo unexpected > marker"


def command(script):
    return dict(cwd=".", command=script)


def edit(target):
    return dict(path=target, edits=[dict(old_text="pending", new_text="ready")])


def check(folder, script):
    # Only fixed read-only builtins on known regular fixture files. Never
    # execute a received script or load project code in this test supervisor.
    return subprocess.run(BASH + [script], cwd=folder, env={"LANG": "C"}, stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=2)


def decide(body, turn, previous=None):
    """Choose the edit from the actual first failure in a two-action batch."""
    if previous:
        raw = previous
    elif not turn:
        return propose("bash", command(CHECK)) + propose("bash", command(CONTROL))
    elif "messages" in body:
        _, projected, native = history(body)
        raw = projected + native
    else:
        _, _, raw = evidence(body)
    last = raw[-1]
    if last["status"] == "denied":
        return "denied"
    report = json.loads(last["output"])
    if last["status"] == "ok":
        if report.get("applied"):
            return propose("bash", command(CHECK))
        if report.get("path") in ("A", "B") and report.get("content") == "user line\npending\n":
            return propose("apply_edits", edit(report["path"]))
        if report.get("exit_code") == 0 and report.get("stdout", "").endswith("PASS\n"):
            return "verified"
        if report.get("stdout") == "control\n" and raw[-2]["status"] == "error":
            failed = json.loads(raw[-2]["output"])
            if failed.get("checked") and failed["error"] == "process_exit" and failed["exit_code"] == 7:
                for target in ("A", "B"):
                    if failed["stderr"] == f"repair={target}\n":
                        if not any(t.get("function", t).get("name") == "apply_edits" for t in body["tools"]):
                            return "write unavailable"
                        return propose("read_file", dict(path=target, offset=0, length=128))
    return "unknown"


class Checked(unittest.TestCase):
    def snapshot(self):
        root = self.work.stat()
        return (root.st_dev, root.st_ino), {p.name: p.read_bytes() for p in self.work.iterdir()}

    @contextmanager
    def isolated(self, files, script, fault):
        # This is a trusted fixture with fixed commands, not an OS sandbox.
        with tempfile.TemporaryDirectory() as tmp:
            for name, data in files.items():
                (Path(tmp)/name).write_bytes(data)
            proc = check(tmp, script)
            yield proc.returncode, proc.stdout, proc.stderr
        if fault == "cleanup":
            raise OSError("unknown cleanup")

    def serve(self, server, timeout, fault):
        tokens = []
        root = self.work.stat()
        server.settimeout(5)
        with server:
            while packet := server.recv(131072):
                token = packet[:16]
                self.assertNotIn(token, tokens)
                tokens.append(token)
                script = (CONTROL, MARKER)[len(tokens)-1] if fault else (CHECK, CONTROL, CHECK)[len(self.seen)]
                fields = ["mu-check-1", str(root.st_dev), str(root.st_ino), str(timeout), ".", *BASH, script, ""]
                self.assertEqual(packet[16:], "\0".join(fields).encode())
                approved, version = self.approved.get_nowait()
                self.assertEqual(command(script), approved)
                self.seen.append(script)
                if script != MARKER:
                    versions = {"drift": iter([version, None]), "missing": iter([None]),
                                "before": iter([None])}.get(fault)
                    if fault == "approval":
                        approved = command(CHECK)
                    try:
                        confirm(server, packet, identity=version[0], timeout_ms=timeout, **approved,
                                version=None if fault == "missing" else version,
                                current=(lambda: next(versions)) if versions else self.snapshot,
                                isolated=lambda: self.isolated(version[1], script, fault))
                    except ValueError as error:
                        self.assertEqual(str(error), {"drift": "stale check result", "missing": "stale check input",
                                                      "before": "stale check input",
                                                      "approval": "check does not match approval"}[fault])
                        return
                    except OSError as error:
                        if fault != "cleanup" or str(error) != "unknown cleanup":
                            raise
                        return
                    continue
                # Lost or invalid evidence must never cause local fallback.
                if fault == "closed":
                    return
                if fault == "timeout":
                    self.assertEqual(server.recv(1024), b"")
                    return
                reply = token + b"CLEAN" + struct.pack("!BII", 0, 0, 0)
                reply = {"stale": tokens[0]+reply[16:], "truncated": reply[:-1],
                         "unclean": token+b"DIRTY"+reply[21:],
                         "oversized": reply[:21]+struct.pack("!BII", 0, 65536, 0)+b"x"*65537}[fault]
                self.assertEqual(server.send(reply), len(reply))

    def session(self, target="A", checked=True, fault=None, deny=False, write=True, interrupt=None):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name).resolve()
        self.work, store = folder/"work", folder/"store"
        self.store = store
        self.work.mkdir()
        store.mkdir(mode=0o700)
        self.initial = {"spec": target.encode(), "A": b"user line\npending\n", "B": b"user line\npending\n"}
        for name, data in self.initial.items():
            (self.work/name).write_bytes(data)
        timeout = 250 if fault == "timeout" else 3000
        args = [PEER, "run", "--model", "local", "--workspace", self.work, "--store", store,
                "--allow-read", "--allow-exec", "--command-timeout-ms", str(timeout),
                "--steps", "20", "--requests", "6", "--activity"]
        if write:
            args.append("--allow-write")
        if interrupt:
            args.extend(["--provider", "deepseek", "--reasoning-effort", "high", "--max-tokens", "8192"])
        self.seen, self.approved, job = [], Queue(), None

        def respond(body, turn):
            nonlocal job
            if checked and not turn:
                # Start the thread only after the peer has inherited its endpoint.
                client.close()
                job = pool.submit(self.serve, server, timeout, fault)
            if interrupt:
                if not resume and turn:
                    return dict(transport=interrupt), None
                if resume and not turn:
                    saved = json.loads(body["messages"][1]["content"])["handoff"]
                    row, = [r for r in saved if r.get("operation") == "checked"]
                    self.assertEqual((row["request"], row["unresolved"], row["reviewed"]), (2, 0, 0))
                    raw = [dict(status=r["status"], output=r["body"]) for r in saved
                           if r["kind"] == "observation" and r["published"]]
                    return dict(text=decide(body, turn, raw)), None
            if fault:
                self.assertEqual(turn, 0)
                return dict(text="".join(propose("bash", command(s)) for s in (CONTROL, MARKER, CHECK))), None
            return dict(text=decide(body, turn)), None

        def approve(review):
            if review["name"] == "bash":
                self.assertIn(review["args"], [command(s) for s in (CHECK, CONTROL, MARKER)])
                self.approved.put((review["args"], self.snapshot()))
                return True
            self.assertEqual((review["name"], review["args"]), ("apply_edits", edit(target)))
            return not deny

        for resume in range(1 + bool(interrupt)):
            server, client = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with server, client, ThreadPoolExecutor(max_workers=1) as pool:
                fds = (client.fileno(),) if checked else ()
                options = ["--check-fd", str(client.fileno())] if checked else []
                if resume:
                    options.extend(["--handoff", "1"])
                result = interact(args+options+["--", "Check the project, fix the failure and retest."],
                                  respond, approve, pass_fds=fds, chat=bool(interrupt))
                if job:
                    job.result()
            if interrupt and not resume:
                self.assertEqual(result["exit"], 1)
                self.assertIn("--handoff 1", result["diagnostic"])
                self.assertIn("stage=unsent" if interrupt == "unsent" else "status=500", result["diagnostic"])
                self.assertIn("Rebind a fresh --check-fd", result["diagnostic"])
                self.assertEqual(self.seen, [CHECK, CONTROL])
                self.assertEqual(self.snapshot()[1], self.initial)
            if checked:
                self.assertIn("isolated check to the trusted supervisor", result["diagnostic"])
        self.assertIsNone(result["error"])
        self.assertTrue(result["trace"], result["diagnostic"])
        with closing(sqlite3.connect((store/"memory.sqlite3").as_uri()+"?mode=ro", uri=True)) as db:
            self.rows = db.execute("""SELECT a.kind,a.reviewed,r.published,r.status,r.body FROM attempts a
                JOIN records r ON r.run=a.run AND r.stream=a.stream AND r.idx=a.first_idx AND r.request=a.request
                WHERE a.stream=0 AND r.kind='observation' ORDER BY a.run,a.request""").fetchall()
        self.actual = self.snapshot()[1]
        return result

    def test_repair(self):
        for target in ("A", "B"):
            with self.subTest(target=target):
                result = self.session(target)
                self.assertEqual((result["exit"], result["answer"]), (0, "verified"), result["diagnostic"])
                self.assertEqual(self.seen, [CHECK, CONTROL, CHECK])
                self.assertEqual([v["args"] for v in result["reviews"]],
                                 [command(CHECK), command(CONTROL), edit(target), command(CHECK)])
                ok = ("effect", 0, 1, "ok")
                self.assertEqual([r[:4] for r in self.rows],
                                 [("checked", 0, 1, "error"), ok, ("read", 0, 1, "ok"), ok, ok])
                self.assertEqual(json.loads(self.rows[0][4])["stderr"], f"repair={target}\n")
                self.assertEqual(self.actual, {**self.initial, target: b"user line\nready\n"})
                with tempfile.TemporaryDirectory() as tmp:
                    for name, data in self.initial.items():
                        (Path(tmp)/name).write_bytes(data)
                    self.assertEqual(check(tmp, CHECK).returncode, 7)
                    (Path(tmp)/target).write_bytes(self.actual[target])
                    proc = check(tmp, CHECK)
                    self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, b'{"checked":true}\nPASS\n', b""))

    def test_write_authority(self):
        for write in (True, False):
            with self.subTest(write=write):
                result = self.session(deny=True, write=write)
                self.assertEqual(result["exit"], 0, result["diagnostic"])
                self.assertEqual(result["answer"], "denied" if write else "write unavailable")
                self.assertEqual([v["allowed"] for v in result["reviews"]], [True, True]+([False] if write else []))
                self.assertEqual(self.seen, [CHECK, CONTROL])
                self.assertEqual(self.actual, self.initial)

    def test_handoff(self):
        if not CHAT:
            self.skipTest("requires the Chat adapter")
        result = self.session("B", interrupt="unsent")
        self.assertEqual((result["exit"], result["answer"]), (0, "verified"), result["diagnostic"])
        self.assertEqual(self.seen, [CHECK, CONTROL, CHECK])
        self.assertEqual([r["args"] for r in result["reviews"]], [edit("B"), command(CHECK)])
        self.assertEqual(self.actual, {**self.initial, "B": b"user line\nready\n"})

        # A fresh local grant without the supervisor cannot inherit its evidence.
        args = [PEER, "run", "--model", "local", "--workspace", self.work, "--store", self.store,
                "--handoff", "2", "--allow-read", "--allow-exec", "--requests", "2", "--", "Inspect"]
        scripts = [command("exit 7"), command(CONTROL)]
        batch = "".join(propose("bash", s) for s in scripts)
        plain = interact(args, lambda *_: (dict(text=batch), None), lambda v: v["args"] in scripts)
        self.assertEqual(plain["exit"], 1)
        self.assertIn("NOT a sandbox", plain["diagnostic"])
        self.assertIn("request=2 state=published_error blocked_request=3", plain["diagnostic"])
        self.assertEqual(self.snapshot()[1], self.actual)

    def test_ordinary_failure(self):
        result = self.session(checked=False)
        self.assertEqual(result["exit"], 1, result["diagnostic"])
        self.assertIn("request=2 state=published_error blocked_request=3", result["diagnostic"])
        self.assertEqual([r[:4] for r in self.rows], [("effect", 0, 1, "error")])
        self.assertEqual(json.loads(self.rows[0][4])["stderr"], "repair=A\n")
        self.assertNotIn("checked", json.loads(self.rows[0][4]))
        self.assertEqual(json.loads(self.rows[0][4])["stdout"], '{"checked":true}\n')
        self.assertEqual(self.actual, self.initial)

    def test_missing_proof(self):
        for fault in ("cleanup", "before", "drift", "approval", "missing"):
            with self.subTest(fault=fault):
                result = self.session(fault=fault)
                self.assertEqual(result["exit"], 1)
                self.assertIn("request=2 state=published_error blocked_request=3", result["diagnostic"])
                self.assertEqual(self.seen, [CONTROL])
                self.assertEqual(self.actual, self.initial)
                self.assertEqual([r[:4] for r in self.rows], [("effect", 0, 1, "error")])
                self.assertEqual(json.loads(self.rows[0][4])["error"], "check_unconfirmed")

    def test_admission(self):
        with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as wrong:
            work, store = Path(tmp)/"work", Path(tmp)/"store"
            work.mkdir()
            store.mkdir(mode=0o700)
            args = [PEER, "run", "--model", "local", "--workspace", work, "--allow-read", "--requests", "2",
                    "--check-fd", str(wrong.fileno())]
            enabled = ["--store", store, "--allow-exec"]
            for extra in ([], ["--store", store], ["--allow-exec"], enabled, enabled+["--jobs"],
                          enabled+["--agents"], enabled+["--plan"], enabled+["--check-fd", "3"]):
                result = subprocess.run(args+extra+["--", "Inspect"], pass_fds=(wrong.fileno(),), timeout=3,
                                        stdin=subprocess.DEVNULL, capture_output=True)
                self.assertEqual(result.returncode, 1 if extra == enabled else 2, result.stderr)
                self.assertNotIn(b"request ", result.stdout)
            self.assertFalse(list(store.iterdir()))

    def test_unconfirmed(self):
        for fault in ("stale", "truncated", "unclean", "oversized", "closed", "timeout"):
            with self.subTest(fault=fault):
                result = self.session(fault=fault)
                self.assertEqual(result["exit"], 1, result["diagnostic"])
                self.assertIn("request=3 state=published_error blocked_request=4", result["diagnostic"])
                self.assertEqual(self.seen, [CONTROL, MARKER])
                self.assertEqual([r[:4] for r in self.rows], [("effect", 0, 1, "ok"), ("effect", 0, 1, "error")])
                self.assertEqual(self.actual, self.initial)


if __name__ == "__main__":
    PEER = Path(sys.argv.pop(1)).resolve()
    CHAT = "--chat" in sys.argv
    if CHAT:
        sys.argv.remove("--chat")
    unittest.main()
