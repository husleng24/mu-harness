"""Recover two separately approved streams after the live foreground log has expired."""
import argparse
import json
from pathlib import Path
import re
import tempfile

from chat_budget import history
from paired import compact
from repository import propose
from terminal import interact

RUN = dict(cwd=".", command="sh emit.sh")
SHORT = dict(cwd=".", command="true")
REPLACE = dict(cwd=".", command="printf '%2049s' .")
SCRIPT = "cat one\ncat two >&2\n"


def select_page(view, stream):
    """Decide using only the current public index, never the scripted order of reads."""
    commands = [e for e in view["events"] if e["tool"] == "bash"]
    assert len(commands) == 4
    source = re.search(r" log_job=([0-9a-f]{16}) retention=last_2_truncated", commands[0]["detail"])
    assert source
    pages = [e for e in view["events"] if e["tool"] == "read_job"]
    assert [e["status"] for e in pages] == ["ok", "ok", "denied", "ok", "error"]
    assert "detail" not in pages[2] and pages[4]["detail"] == "Expired foreground log"
    assert json.loads(pages[3]["key"])["offset"] == {"from": 2047, "find": "."}
    assert pages[3]["detail"] == f"{source[1]} stdout[2047,2048)/2049 find_from=2047 matched=yes"
    wanted = f"{source[1]} {stream}[2048,2049)/2049"
    page, = [e for e in pages if e["status"] == "ok" and e["detail"] == wanted]
    return propose("read_evidence", dict(source_revision=view["source_revision"], record=page["record"]))


def exercise(peer, mode, store, swap, jobs):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp, "work")
        root.mkdir()
        (root/"emit.sh").write_text(SCRIPT)
        (root/"noise").write_text("filler")
        # Swap the streams AND the order of the two reads. Both traces send A, then B.
        expected = "BA" if swap else "AB"
        for name, marker in zip(("one", "two"), expected):
            (root/name).write_text("."*2048+marker)

        pages, retrieved = {}, []
        streams = ("stderr", "stdout") if swap else ("stdout", "stderr")
        handle = None
        seek = {"from": 2047, "find": "."}

        def query(stream, offset=2048):
            return dict(job=handle, stream=stream, offset=offset, limit=1)

        def approve(review):
            args = review["args"]
            if review["name"] == "bash":
                return args in (RUN, SHORT, REPLACE) and (root/"emit.sh").read_text() == SCRIPT
            return review["name"] == "read_job" and args in [query(s) for s in streams]+[query("stdout", seek)]

        def respond(body, turn):
            nonlocal handle
            projected, raw, native = history(body)
            if turn:
                receipt = (raw+native)[-1]
                output = receipt["output"]
                assert receipt["status"] == {4: "denied", 6: "error"}.get(turn, "ok")
                if turn == 1:
                    process = json.loads(output)
                    assert process["exit_code"] == 0 and process["stdout"] == process["stderr"] == "."*2048
                    assert process["stdout_truncated"] and process["stderr_truncated"]
                    assert "stdout_tail" not in process and "stderr_tail" not in process
                    handle = process["log_job"]
                    (root/"one").unlink()
                    (root/"two").unlink()
                elif turn in (2, 3):
                    page = json.loads(output)
                    assert page["job"] == handle and page["escaped_bytes"] == "AB"[turn-2]
                    assert page["stream"] == streams[turn-2]
                    assert page["start"] == 2048 and page["next"] == page["end"] == 2049
                    pages[streams[turn-2]] = output
                elif turn == 5:
                    short, page, first, second = [json.loads(r["output"]) for r in (raw+native)[-4:]]
                    assert "log_job" not in short and page["job"] == handle
                    assert page["matched"] and page["start"] == 2047 and page["escaped_bytes"] == "."
                    assert len({handle, first["log_job"], second["log_job"]}) == 3
                elif turn == 6:
                    assert output == "Expired foreground log"
                elif 7 <= turn <= 77:
                    assert json.loads(output)["content"] == "filler"
                elif turn > 77:
                    assert json.loads(output)["stream"] == ("stdout", "stderr")[turn-78]
                    retrieved.append(output)

            if turn == 0:
                answer = propose("bash", RUN)
            elif turn in (1, 2):
                answer = propose("read_job", query(streams[turn-1]))
            elif turn == 3:
                answer = propose("read_job", query("stdout", 0))
            elif turn == 4:
                answer = (propose("bash", SHORT) + propose("read_job", query("stdout", seek)) +
                          2*propose("bash", REPLACE))
            elif turn == 5:
                answer = propose("read_job", query("stdout"))
            elif turn < 77:
                answer = propose("read_file", dict(path="noise", offset=0, length=6))
            elif turn in (77, 78):
                assert "read_job" not in compact(projected[0]["records"])
                assert all("read_job" not in compact(m) for m in body["messages"] if m["role"] == "assistant")
                view = json.loads(projected[0]["derived_summary"])
                answer = select_page(view, ("stdout", "stderr")[turn-77])
            else:
                assert turn == 79
                answer = "".join(json.loads(r)["escaped_bytes"] for r in retrieved)
            return dict(text=answer), None

        args = [str(peer), "run", "--provider", "deepseek", "--model", "local",
                "--workspace", str(root), "--allow-read", "--allow-exec", "--steps", "180",
                "--requests", "80", "--command-timeout-ms", "5000", "--reasoning-effort", "high",
                "--max-tokens", "1024", "--memory", mode]
        if mode == "checkpoint":
            args += ["--memory-trigger-groups", "8", "--memory-keep-groups", "2"]
        if jobs:
            args.append("--jobs")
        if store:
            path = Path(tmp, "store")
            path.mkdir(mode=0o700)
            args += ["--store", str(path)]
        result = interact(args+["--", "Report the saved stdout and stderr bytes, in that order."],
                          respond, approve, chat=True)
        assert result["exit"] == 0 and not result["error"], result["diagnostic"][-320:]
        assert len(result["trace"]) == 80
        assert [r["allowed"] for r in result["reviews"]] == [True, True, True, False]+[True]*5
        assert retrieved == [pages["stdout"], pages["stderr"]]
        assert result["answer"] == expected


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("peer", type=Path)
    parser.add_argument("--store", action="store_true")
    parser.add_argument("--jobs", action="store_true")
    args = parser.parse_args()
    for profile in ("decision", "checkpoint"):
        for reverse in (False, True):
            exercise(args.peer.resolve(), profile, args.store, reverse, args.jobs)
        print(profile, "recovered both approved log streams after 71 groups")
