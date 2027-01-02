"""Exercise the actual Chat serializer at fixed action counts with no provider or credentials."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import tempfile
from zipfile import ZipFile

from agent import interact, tool_calls
from paired import compact
from repository import propose

PROFILES = ((2, 2), (8, 2), (4, 2), (3, 1), (2, 1))
TASK = "Recover the original first file by historical reference and return its first line."
CAPACITY = "Chat request exceeds byte capacity before transmission"


def chat_line(text, turn):
    calls = [dict(type="function", id=f"t{turn}c{i}",
                  function=dict(name=a["name"], arguments=compact(a["arguments"])))
             for i, a in enumerate(tool_calls(text))]
    m = dict(role="assistant", content=None if calls else text)
    if calls:
        m.update(tool_calls=calls, reasoning_content=f"segment{turn}")
    choice = dict(index=0, message=m, finish_reason="tool_calls" if calls else "stop")
    return compact(dict(id=f"r{turn}", choices=[choice]))


def batches(path):
    with ZipFile(path) as archive:
        row = json.loads(archive.read("paid.json"))
    groups = [e["call_groups"] for e in row["events"]]
    # Use only bounded equality classes, never a command, path or byte of model output.
    assert row["task"] == "tengo-destructuring-bindings" and row["history"] == "checkpoint"
    assert len(groups) == 71 and sum(map(len, groups)) == 286
    assert all(1 <= len(batch) <= 8 for batch in groups)
    assert all(type(k) is int and 1 <= k <= 224 for batch in groups for k in batch)
    assert groups[0][0] == 1 and [i for i, batch in enumerate(groups) if 1 in batch] == [0, 9]
    return groups


def history(body):
    """Return the prior projection and the ordered public observations in a Chat request."""
    messages = body["messages"]
    projected = [json.loads(m["content"]) for m in messages if m["role"] == "user"][1:]
    raw = [o for p in projected for o in p["records"] if o["kind"] == "observation"]
    native = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
    return projected, raw, native


def run(peer, groups, trigger, keep, width, every, code="AMBER", *, flash=False):
    if not 0 < width <= 4096 or every < 0 or (every and width % every):
        raise ValueError("invalid synthetic read or quoting interval")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        unit = ("." * (every - 1) + '"') if every else "."
        pad = unit * (width // len(unit))
        first = (code + "\n" + pad)[:width]
        (root / "first").write_text(first)
        (root / "sample").write_text(pad * 224)

        def read(k):
            return dict(path="first" if k == 1 else "sample", offset=(k - 1) * width, length=width)

        def respond(body, turn):
            assert body["reasoning_effort"] == "high" and body["max_tokens"] == 16384
            assert not set(t["function"]["name"] for t in body["tools"]) - {"read_file", "read_evidence"}
            projected, raw, native = history(body)
            observed = raw + native
            if turn:
                count = len(groups[turn-1]) if turn <= len(groups) else 1
                assert len(observed) >= count and all(o["status"] == "ok" for o in observed)
                latest = [json.loads(o["output"]) for o in observed[-count:]]
                if turn <= len(groups):
                    for k, report in zip(groups[turn-1], latest):
                        expected = read(k)
                        assert report["path"] == expected["path"] and report["offset"] == expected["offset"]
                        assert report["content"] == (first if k == 1 else pad)
            if turn == 10:
                (root / "first").unlink()
            if turn < len(groups):
                action = "".join(propose("read_file", read(k)) for k in groups[turn])
            elif turn == len(groups):
                snapshot = json.loads(projected[0]["derived_summary"])
                key = f"read_file first @0+{width}"
                row, = [s for s in snapshot["states"] if s["key"] == key]
                assert not (root / "first").exists() and "text=" not in row["last"]
                action = propose("read_evidence", dict(source_revision=snapshot["source_revision"], record=row["record"]))
            else:
                assert turn == len(groups)+1 and latest[0]["path"] == "first" and latest[0]["content"] == first
                action = latest[0]["content"].splitlines()[0]
            return dict(text=action, native=len(native), raw=len(raw)), None

        def encode(text, turn):
            line = chat_line(text, turn)
            if flash and turn == 11:
                # Force one model-window transition after removing the file.
                # The estimator must discard this anchor for the new prefix.
                packet = json.loads(line)
                packet["usage"] = dict(prompt_tokens=983610, completion_tokens=6, total_tokens=983616)
                return compact(packet)
            return line

        command = [peer, "run", "--provider", "deepseek", "--model", "deepseek-flash" if flash else "local", "--reasoning-effort", "high",
                   "--workspace", root, "--allow-read", "--steps", "768", "--requests", "256",
                   "--max-tokens", "16384"]
        if flash:
            mode = "native"
            command += ["--memory", mode]
        else:
            command += ["--memory-keep-groups", str(keep)]
            if trigger is None:
                mode = f"capacity/{keep}"
                command += ["--memory", "capacity"]
            elif trigger != keep:
                mode = f"{trigger}/{keep}"
                command += ["--memory", "checkpoint", "--memory-trigger-groups", str(trigger)]
            else:
                mode = "decision"
        result = interact(command + ["--", TASK], respond, True, encode)
        trace = result["trace"]
        fields = dict(s.split("=", 1) for s in result["diagnostic"].split() if "=" in s)
        assert not result["error"] and fields["host_api"] == fields["host_error"] == fields["summary_dispatches"] == "0"
        assert fields["memory_error"] == "none" and int(fields["main_http_attempts"]) == len(trace)
        recovered = result["exit"] == 0 and result["answer"] == code
        if recovered:
            assert len(trace) == len(groups)+2 and fields["finish"] == "0"
        else:
            assert result["exit"] == 1 and result["answer"] == CAPACITY and fields["finish"] == "3", result["answer"][:90]
        assert int(fields["main_dispatches"]) == len(trace)+int(not recovered)
        if flash:
            assert recovered and len(trace) == len(groups)+2
            assert trace[11]["native"] == 0 and fields["memory"] == "native"
            assert max(t["bytes"] for t in trace) == int(fields["peak_request_bytes"])
        else:
            assert all(t["bytes"] <= 262144 for t in trace)
        stream = sha256()
        for entry in trace:
            stream.update(entry["request"].encode()+b"\n")
        return dict(history=mode, width=width, quote_every=every, recovered=recovered,
                    stop="complete" if recovered else "request_capacity", calls=len(trace),
                    dispatches=int(fields["main_dispatches"]), peak=max(t["bytes"] for t in trace),
                    total=sum(t["bytes"] for t in trace), native_requests=sum(t["native"]>0 for t in trace),
                    rebuilds=sum(t["native"]==0 for t in trace[1:]), digest=stream.hexdigest())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("peer", type=Path)
    p.add_argument("artifact", type=Path)
    p.add_argument("--smoke", action="store_true", help="exercise both ordinary and heavily escaped text")
    selection = p.add_mutually_exclusive_group()
    selection.add_argument("--capacity", action="store_true", help="measure the capacity policy with two retained groups")
    selection.add_argument("--native", action="store_true", help="Flash with a simulated near-window usage")
    args = p.parse_args()
    groups = batches(args.artifact)
    if args.capacity and args.smoke:
        p.error("--capacity and --smoke cannot be combined")
    if args.native:
        for width in ([4096] if args.smoke else [1024, 2048, 4096]):
            for every in ([4] if args.smoke else [0, 32, 8, 4]):
                print(compact(run(args.peer, groups, None, None, width, every, flash=True)), flush=True)
        return
    if args.smoke:
        for trigger, keep, width, every, code in ((8, 2, 1024, 0, "AMBER"), (3, 1, 4096, 4, "IVORY"),
                                                 (8, 2, 4096, 4, "IVORY")):
            row = run(args.peer, groups, trigger, keep, width, every, code)
            # Keep the two successful controls. A changed policy may also
            # finish the stressed 8/2 case instead of rejecting a full request.
            if trigger != 8 or width == 1024:
                assert row["recovered"]
            print(compact(row))
        return
    profiles = [(None, 2)] if args.capacity else PROFILES
    for trigger, keep in profiles:
        for width in (1024, 2048, 4096):
            for every in (0, 32, 8, 4):
                print(compact(run(args.peer, groups, trigger, keep, width, every)), flush=True)


if __name__ == "__main__":
    main()
