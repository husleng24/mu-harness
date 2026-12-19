"""Inspect the actual CLI handoff for public fixtures before model trials."""
import json
import os
from pathlib import Path
import sys
import tempfile

from agent import interact
from paired import compact
from workspace import evidence


def tool(name, **args):
    return "<tool_call>" + compact(dict(name=name, arguments=args)) + "</tool_call>"


def read(path="service.ini", length=4096, offset=0):
    return tool("read_file", path=path, offset=offset, length=length)


def edit(old="PENDING", new="CURRENT", path="service.ini"):
    return tool("edit_file", path=path, old_text=old, new_text=new)


def verify():
    return tool("run_process", cwd=".", argv=["grep", "-Fx", "release=CURRENT", "service.ini"])


def inspect(peer, mode, profile, partial):
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], prefix="mu-behavior-") as tmp:
        root = Path(tmp)
        (root/"service.ini").write_text("release=PENDING\nregion=west\n")
        (root/"rules.txt").write_text("example\n")
        if partial:
            (root/"extra.txt").write_bytes(b"x\x00y")
        seq = [read(), read("rules.txt"), edit("PENDING\nregion=west", "CURRENT\nregion=east"),
               read(length=64)]
        if profile == "verify":
            seq += [verify()]
        if profile == "scan":
            seq += [tool("search_text", directory=".", file_pattern="*.txt", query="missing")]

        def respond(body, turn):
            if turn < len(seq):
                return dict(text=seq[turn]), None
            task, view, raw = evidence(body)
            if task != "Update release. Preserve region." or not raw:
                raise ValueError("Missing history")
            print(mode, profile, partial, compact(body["input"]), flush=True)
            if turn == len(seq) and mode == "decision":
                state, = [s for s in view["states"] if s["key"].startswith("read_file service.ini @0+4096")]
                return dict(text=tool("read_evidence", source_revision=view["source_revision"],
                                      record=state["record"])), None
            return dict(text="DONE"), None

        trial = interact([peer, tmp, mode, "10", profile, "Update release. Preserve region."], respond, False)
        if trial["exit"] or trial["error"] or (root/"service.ini").read_text() != "release=CURRENT\nregion=east\n":
            raise RuntimeError(trial["diagnostic"])


if __name__ == "__main__":
    for policy in ("keep", "checkpoint", "decision"):
        inspect(sys.argv[1], policy, "file", False)
    inspect(sys.argv[1], "decision", "verify", False)
    for missing in (False, True):
        inspect(sys.argv[1], "decision", "scan", missing)
