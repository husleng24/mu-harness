"""Exercise the isolated Chat worker without a provider, network, or host mounts."""
import argparse
import hashlib
import json
from os.path import commonprefix
from pathlib import Path
import select
import subprocess
import tempfile

MODEL = "deepseek-ai/DeepSeek-V4.1-Flash"
TASK = ("Follow NEXT from first until END. Compare result with target. If the comparison fails, "
        "recover the first CODE from historical evidence, replace unset in result and verify again.")
COMPARE = ("run_process", dict(cwd=".", argv=["cmp", "result", "target"]))


def read_file(path):
    return "read_file", dict(path=path, offset=0, length=4096)


def head(path):
    return "run_process", dict(cwd=".", argv=["head", "-n", "2", path])


def diagnose(path):
    if path != "first":
        return head(path)
    return "run_process", dict(cwd=".", argv=["sh", "-c", 'head -n 2 "$1" >&2 && exit 7', "check", path])


def edit(report):
    # head returns two lines. A full read also includes the fixture's padding.
    first, code, padding = report.split("\n", 2)
    if not first.startswith("NEXT=") or not code.startswith("CODE=") or padding.strip("."):
        raise ValueError("unexpected report")
    return "edit_file", dict(path="result", old_text="unset", new_text=code[5:])


def choose(messages, read, use_report):
    """Make the next choice solely from this request, including the actual process exit."""
    latest = messages[-1]
    data = json.loads(latest["content"])
    if "task" in data:
        return read("first")
    if latest["role"] == "user":
        lookup = data["records"][-2].get("name") == "read_evidence"
        data = data["records"][-1]
    else:
        lookup = messages[-2]["tool_calls"][-1]["function"]["name"] == "read_evidence"
    out = json.loads(data["output"])
    if out.get("exit_code") == 1 and out["error"] == "process_exit" and data["status"] == "error":
        snapshot = next(m for m in reversed(messages) if m["role"] == "user")
        view = json.loads(json.loads(snapshot["content"])["derived_summary"])
        if read is read_file:
            row, = (s for s in view["states"] if s["key"] == "read_file first @0+4096")
        else:
            status = "error" if read is diagnose else "ok"
            row, = (e for e in view["events"] if e["tool"] == "run_process" and
                    e["status"] == status and json.loads(e["key"]) == read("first")[1])
            prefix = ("child_exit=7 error=process_exit streams_complete=yes stdout=empty stderr_text="
                      if read is diagnose else "child_exit=0 streams_complete=yes stderr=empty stdout_text=")
            if use_report and row["detail"].startswith(prefix):
                return edit(row["detail"][len(prefix):])
        return "read_evidence", dict(source_revision=view["source_revision"], record=row["record"])
    if read is diagnose and out.get("exit_code") == 7 and out["error"] == "process_exit":
        if data["status"] != ("ok" if lookup else "error") or not out["stderr"].startswith("NEXT="):
            raise ValueError("missing failure evidence")
        if lookup:
            return edit(out["stderr"])
        return read(out["stderr"].splitlines()[0][5:])
    if data["status"] != "ok":
        fields = ("error", "code", "started", "launch_errno", "exit_code", "signal", "applied")
        detail = {k: out[k] for k in fields if k in out}
        raise ValueError(f"unexpected {data['status']} at record {data.get('record')}: {detail}")
    if "content" in out or out.get("stdout", "").startswith("NEXT="):
        content = out["content"] if "content" in out else out["stdout"]
        if lookup:
            return edit(content)
        first = content.splitlines()[0]
        return COMPARE if first == "NEXT=END" else read(first[5:])
    if out.get("applied") is True:
        return COMPARE
    if out.get("exit_code") == 0 and out["error"] == "none":
        return None
    raise ValueError("unrecognized observation")


def reply(turn, call, final="Verified."):
    message = dict(role="assistant", content=final if call is None else None)
    if call:
        name, args = call
        fn = dict(name=name, arguments=json.dumps(args))
        message["tool_calls"] = [dict(type="function", id=f"c{turn}", function=fn)]
    choice = dict(index=0, message=message, finish_reason="tool_calls" if call else "stop")
    return json.dumps(dict(id=f"r{turn}", choices=[choice])) + "\n"


def drive(container, extended, limit, read, use_report):
    sizes = []
    previous, shared = "", 0
    with subprocess.Popen(["docker", "start", "-ai", container], text=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            while select.select([proc.stdout], [], [], 15)[0]:
                line = proc.stdout.readline()
                if not line:
                    raise RuntimeError("worker returned no diagnostics")
                packet = json.loads(line)
                if "dispatches" in packet:
                    return packet, proc.wait(timeout=10), sizes, shared
                if (len(sizes) >= limit or packet["model"] != MODEL or
                        packet.get("reasoning_effort") != ("high" if extended else None) or
                        packet["max_tokens"] != 16384 or packet["stream"]):
                    raise ValueError("unexpected model configuration or dispatch")
                sizes.append(len(line.encode()) - 1)
                shared += len(commonprefix([previous, line]).encode())
                previous = line
                call = choose(packet["messages"], read, use_report)
                proc.stdin.write(reply(len(sizes), call))
                proc.stdin.flush()
            raise TimeoutError("no worker response")
        finally:
            proc.stdin.close()
            if proc.poll() is None:
                proc.kill()


def exercise(binary, image, count, code, profile, read=read_file, report=None):
    extended = profile != "search"
    limit = 256 if extended else 20
    # The expected route is private to the verifier. Both binaries receive
    # exactly the same task, budget and selector for the report comparison.
    lookup = report != "inline"
    required = count + 4 + int(lookup)
    complete = required <= limit
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        work = root / "in"
        work.mkdir()
        paths = ["first"] + [hashlib.sha256(f"{code}-{i}".encode()).hexdigest()[:10] for i in range(1, count)]
        for path, nxt in zip(paths, paths[1:] + ["END"]):
            value = code if path == "first" else path
            (work / path).write_text(f"NEXT={nxt}\nCODE={value}\n".ljust(4096, "."))
        (work / "target").write_text(code + "\n")
        # Create the editable target as the worker user. Files copied from a
        # hosted runner can have a different owner inside the container.
        cmd = ["docker", "create", "--network=none", "-i", "-w", "/app", image,
               "sh", "-ec", 'printf "%s\\n" unset >result; exec "$@"', "fixture",
               "/tmp/mu-worker", "--isolated-harbor", MODEL, "--" + profile, TASK]
        container = subprocess.check_output(cmd, text=True).strip()
        try:
            subprocess.run(["docker", "cp", str(binary), container + ":/tmp/mu-worker"], check=True)
            subprocess.run(["docker", "cp", str(work) + "/.", container + ":/app"], check=True)
            packet, status, sizes, shared = drive(container, extended, limit, read, report in ("lookup", "inline"))
            subprocess.run(["docker", "cp", container + ":/app/result", root / "out"], check=True)
        finally:
            subprocess.run(["docker", "rm", "-f", container], check=True, stdout=subprocess.DEVNULL)

        calls = min(required, limit)
        actions = calls - int(complete)
        outcomes = (["ok"] * count + ["exit_nonzero"] + ["ok"] * lookup + ["replaced", "ok"])[:actions]
        if read is diagnose:
            outcomes[0] = "exit_nonzero"
        expected = dict(dispatch_limit=limit, dispatches=calls, summary_dispatches=0,
                        steps=2 * actions + 1, executed=actions, observations=actions, outcomes=outcomes,
                        denied=0, invalid=0, cleanup_failed=0, observation_missing=0, chat_error="none",
                        nonzero=outcomes.count("exit_nonzero"), tool_errors=outcomes.count("exit_nonzero"),
                        session_error=0 if complete else 3, finish=0 if complete else -1)
        wrong = [k for k, v in expected.items() if packet.get(k) != v]
        result = (root / "out").read_text()
        if (wrong or len(sizes) != calls or status != int(not complete) or
                result != (code + "\n" if "replaced" in outcomes else "unset\n")):
            raise RuntimeError(f"verification failed: {wrong}, status={status}, calls={len(sizes)}, result={result!r}")
        return dict(files=count, profile=profile, variant=code, reader=read.__name__, report=report,
                    dispatches=calls, steps=packet["steps"], completed=complete,
                    file_matches=result == code + "\n", rechecked=outcomes[-2:] == ["replaced", "ok"],
                    request_bytes=sum(sizes), peak_request_bytes=max(sizes), shared_prefix_bytes=shared)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worker", type=Path)
    parser.add_argument("--baseline", type=Path, help="also run the report comparison on the flags-only worker")
    parser.add_argument("--image", default="ubuntu:24.04", help="local Docker image providing cmp and head")
    args = parser.parse_args()
    print(json.dumps(exercise(args.worker, args.image, 200, "left", "search")), flush=True)
    for mode in ("long", "checkpoint", "checkpoint=2,1", "checkpoint=3,1", "checkpoint=4,2"):
        for count, code, read in [(200, "left", read_file), (200, "right", read_file),
                                  (252, "left", read_file), (200, "left", head)]:
            print(json.dumps(exercise(args.worker, args.image, count, code, mode, read)), flush=True)
        for count, code in [(252, "left"), (252, "right"), (254, "left")]:
            if args.baseline and mode in ("long", "checkpoint"):
                print(json.dumps(exercise(args.baseline, args.image, count, code, mode, head, "lookup")), flush=True)
            print(json.dumps(exercise(args.worker, args.image, count, code, mode, head, "inline")), flush=True)
        if mode in ("long", "checkpoint"):
            # Use one observer on both sides. Older workers count the same
            # failed command again when the selector retrieves it.
            for code in ("red", "sky"):
                for route in ("forced_lookup", "inline"):
                    print(json.dumps(exercise(args.worker, args.image, 252, code, mode, diagnose, route)), flush=True)


if __name__ == "__main__":
    main()
