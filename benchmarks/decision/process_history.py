"""Exchange one stream byte and follow its real receipt through 71 intervening action groups."""
import argparse
import json
from pathlib import Path
import re
import tempfile

from chat_budget import history
from repository import propose
from terminal import interact

COMMAND = dict(cwd=".", command="sh show.sh")
CASES = ((2048, 0, "keep"), (2049, 0, "keep"), (2049, 7, "keep"),
         (2049, 0, "delete"), (2049, 0, "replace"), (8193, 0, "delete"))


def experiment(peer, mode, width, code, change, marker):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        sample = root/"sample"
        original = "."*(width-1)+marker
        sample.write_text(original)
        (root/"noise").write_text("filler")
        script = f"cat sample\nexit {code}\n"
        (root/"show.sh").write_text(script)
        requests, receipts = [], []

        def approve(review):
            return (review["name"] == "bash" and review["args"] == COMMAND
                    and (root/"show.sh").read_text() == script and sample.read_text() == original)

        def respond(body, turn):
            requests.append(body)
            projected, raw, native = history(body)
            if turn:
                last = (raw+native)[-1]
                result = json.loads(last["output"])
                if turn == 1:
                    assert last["status"] == ("error" if code else "ok")
                    assert result["exit_code"] == code and result["stdout"] == original[:2048]
                    assert result["stdout_truncated"] == (width > 2048)
                    assert not result["stderr_truncated"] and not result["output_incomplete"]
                    assert not result["stderr"] and ("log_job" in result) == (width > 2048)
                    if width > 2048:
                        assert re.fullmatch("[0-9a-f]{16}", result["log_job"])
                    if width > 2048 and code:
                        suffix = original[2048:][-256:]
                        assert result["stdout_tail"] == dict(text=suffix, omitted_bytes=width-2048-len(suffix))
                    else:
                        assert "stdout_tail" not in result
                    receipts.append(last["output"])
                    if change == "replace":
                        sample.write_text("."*(width-1)+"Z")
                    if change == "delete":
                        sample.unlink()
                elif turn <= 72:
                    assert last["status"] == "ok" and result["content"] == "filler"
                elif turn == 73:
                    assert last["status"] == "ok" and last["output"] == receipts[0]
                    receipts.append(last["output"])
                else:
                    assert turn == 74
                    if change == "delete":
                        assert last["status"] == "error" and result["code"] == "read_open"
                    else:
                        assert last["status"] == "ok" and result["offset"] == width-1
                        assert result["content"] == ("Z" if change == "replace" else marker)
            if turn == 0:
                step = propose("bash", COMMAND)
            elif turn < 72:
                step = propose("read_file", dict(path="noise", offset=0, length=6))
            elif turn == 72:
                index = json.loads(projected[0]["derived_summary"])
                event, = index["events"]
                assert event["record"] == 3 and event["tool"] == "bash"
                step = propose("read_evidence", dict(source_revision=index["source_revision"], record=3))
            elif turn == 73:
                step = propose("read_file", dict(path="sample", offset=width-1, length=1))
            else:
                step = "done"
            return dict(text=step), None

        args = [str(peer), "run", "--model", "local", "--provider", "deepseek",
                "--workspace", str(root), "--allow-read", "--allow-exec",
                "--steps", "160", "--requests", "75", "--command-timeout-ms", "5000",
                "--max-tokens", "16384", "--reasoning-effort", "high", "--memory", mode]
        if mode == "checkpoint":
            args += ["--memory-trigger-groups", "8", "--memory-keep-groups", "2"]
        result = interact(args+["--", "Compare the last byte of the original and current file."],
                          respond, approve, chat=True)
        assert result["exit"] == 0 and not result["error"], result["diagnostic"][-500:]
        assert len(requests) == 75 and len(receipts) == 2
        assert len(result["reviews"]) == 1 and result["reviews"][0]["allowed"]
        if width <= 2048:
            return requests
        # The paired commands create independent live logs. Replace only
        # the observed nonce after verifying the byte-exact historical lookup.
        handle = json.loads(receipts[0])["log_job"]
        return [json.dumps(body, sort_keys=True).replace(handle, "<log>") for body in requests]


def compare(peer):
    for mode in ("decision", "checkpoint"):
        for width, code, change in CASES:
            a, b = [experiment(peer, mode, width, code, change, s) for s in ("A", "B")]
            assert len(a) == len(b)
            different = [i for i, (x, y) in enumerate(zip(a, b), 1) if x != y]
            visible = width <= 2048 or code != 0
            assert (2 in different) == visible and (74 in different) == visible
            if not visible:
                assert different == ([75] if change == "keep" else [])
            print(json.dumps(dict(mode=mode, width=width, code=code, file=change,
                                  different=different)), flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("peer", type=Path)
    args = parser.parse_args()
    compare(args.peer.resolve())
