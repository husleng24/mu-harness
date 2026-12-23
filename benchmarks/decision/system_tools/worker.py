"""Credential-free container bridge to the real CLI, adapters, Host and approvals."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from terminal import interact

LIMIT = 1048576


def receive():
    line = sys.stdin.buffer.readline(LIMIT+1)
    if not line or len(line) > LIMIT or not line.endswith(b"\n"):
        raise ValueError("Incomplete controller packet")
    return json.loads(line)


def emit(value):
    print(json.dumps(value, ensure_ascii=False, separators=(",", ":")), flush=True)


def relative(path):
    return isinstance(path, str) and path and not path.startswith("/") and all(p not in ("", ".", "..") for p in path.split("/"))


def main():
    initial = receive()
    arm = initial["arm"]
    if arm not in ("base", "lean") or os.getuid() == 0:
        raise ValueError("Invalid worker identity")
    root = Path(initial.get("workspace", "/work"))
    root.mkdir(exist_ok=True)
    for path, text in initial["files"].items():
        if not relative(path):
            raise ValueError("Invalid fixture path")
        target = root/path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    changed = False

    def respond(body, turn):
        nonlocal changed
        if turn == 1:
            path = root/"out/report.ini"
            value = path.read_text()
            if "USER_NOTE=before" in value:
                path.write_text(value.replace("USER_NOTE=before", "USER_NOTE=after"))
                changed = True
        emit(dict(kind="request", body=body, turn=turn))
        packet = receive()
        if packet.get("stop"):
            return {}, "controller_stop"
        # The native response, including private reasoning for protocol replay,
        # stays transient. terminal.interact removes it from its public trace.
        return dict(wire=json.dumps(packet["response"], ensure_ascii=False).encode()), None

    def authorize(review):
        name, args = review["name"], review["args"]
        if name == "bash":
            return args.get("cwd") == "." or relative(args.get("cwd"))
        if name in ("write_file", "apply_edits"):
            return relative(args.get("path"))
        return name == "read_job"

    binary = initial.get("binary", "/opt/"+arm)
    command = [binary, "run", "--provider", "deepseek", "--model", "local", "--reasoning-effort", "low",
               "--workspace", str(root), "--allow-read", "--allow-write", "--allow-exec", "--requests", "16",
               "--steps", "64", "--max-tokens", "4096", "--command-timeout-ms", "5000", "--", initial["task"]]
    result = interact(command, respond, authorize, chat=True, raw_chat=True)
    # Neither model request bodies nor response reasoning leave this result.
    result.pop("trace")
    emit(dict(kind="result", result=result, changed=changed))
    receive()  # Keep the isolated workspace alive for the controller's snapshot.


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        emit(dict(kind="bridge_error", error=type(exc).__name__))
        raise SystemExit(1)
