"""Follow a changing file chain through the real CLI, Codex codec and local tools."""
import argparse
import hashlib
import json
from os.path import commonprefix
from pathlib import Path
import tempfile

from agent import interact, load_reader, local_response, render
from repository import propose
from workspace import evidence

TASK = ("Start at first. Follow NEXT until END, reading each file once. "
        "Retrieve the original first observation by reference and return its CODE and the final CODE.")
NAMED_TASK = ("Start at first. Read each file once. Follow NEXT until END. "
              "Return the original CONFIG_VALUE and final CODE, joined with / and no other text.")
READER_TASK = ("Start at first. Read each file once with read_file, offset 0, length 4096. Follow NEXT until END. "
               "Then use read_evidence to look up the original first file without reopening it. Reply with the "
               "first and last CODE joined by / with no other text. If unavailable, reply UNKNOWN.")


def choose(body):
    """Use only the current model request, with no oracle, remembered text or filesystem."""
    task, view, raw = evidence(body)
    path = "first"
    if raw:
        if any(r["status"] != "ok" for r in raw):
            raise ValueError("unexpected tool failure")
        last = json.loads(raw[-1]["output"])
        if last["path"] == "first" and len(raw) >= 2:
            end = json.loads(raw[-2]["output"])
            if not end["content"].startswith("NEXT=END\n"):
                raise ValueError("missing final observation")
            return "/".join(item["content"].splitlines()[1].partition("=")[2] for item in [last, end])
        path = last["content"].splitlines()[0][5:]
        if path == "END":
            row, = (s for s in view["states"] if s["key"] == "read_file first @0+4096")
            if "CONFIG_VALUE" in task and "excerpt" in row:
                line, = row["excerpt"].splitlines()
                if not line.startswith("CONFIG_VALUE="):
                    raise ValueError("wrong selected identifier")
                return line.partition("=")[2] + "/" + last["content"].splitlines()[1][5:]
            return propose("read_evidence", dict(source_revision=view["source_revision"], record=row["record"]))
    return propose("read_file", dict(path=path, offset=0, length=4096))


def check_index(body, paths, snapshot):
    """Independently check every reference before the first historical lookup."""
    _, view, raw = evidence(body)
    revision = 3 * snapshot + 1
    if (not view or view["kind"] != "mu_decision" or view["events"] or
            view["source_revision"] != revision or view["first_record"] != revision - 6 or
            [o["record"] for o in raw[:2]] != [revision - 4, revision - 1] or
            [json.loads(o["output"])["path"] for o in raw] != paths[snapshot-2:]):
        raise ValueError("inconsistent history window")
    actual = [(s["key"], s["record"], s["applicability"]) for s in view["states"]]
    expected = [(f"read_file {p} @0+4096", 3 * i, "unknown") for i, p in enumerate(paths[:snapshot], 1)]
    if actual != expected:
        raise ValueError("missing, reordered or misbound observation")


def token_prefix(trace, tokenizer):
    """Measure the same requests after local chat templating, without generation."""
    model, name, template = tokenizer
    previous = []
    total = shared = peak = 0
    for row in trace:
        prompt = render(template, json.loads(row["request"]))
        ids = model.tokenize(prompt.encode(), add_bos=False, special=True)
        total += len(ids)
        peak = max(peak, len(ids))
        shared += len(commonprefix([previous, ids]))
        previous = ids
    return dict(tokenizer=name, tokens=total, peak_tokens=peak, shared_prefix_tokens=shared)


def run(peer, stored, count, width, code, scenario="lookup", reader=None, tokenizer=None, checkpoint=False):
    # With trigger 8 and keep 2, the first snapshot is at 9, then every 7 groups.
    interval = 7 if checkpoint else 1
    snapshot = count - (count - 2) % interval
    named = scenario == "named"
    short = scenario == "short"
    task = NAMED_TASK if named else READER_TASK if reader else TASK
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        work = root / "work"
        work.mkdir()
        paths = ["first"] + [hashlib.sha256(str(i).encode()).hexdigest()[:10] for i in range(1, count)]
        for i, (name, nxt) in enumerate(zip(paths, paths[1:]+["END"])):
            value = code if not i else name
            key = "CONFIG_VALUE" if named and not i else "CODE"
            (work / name).write_text(f"NEXT={nxt}\n{key}={value}\n".ljust(4096 if not i else width, "."))
        budget = count + (1 if short or named else 2)
        command = [peer, "run", "--model", "local", "--workspace", work, "--allow-read",
                   "--steps", str(2 * count + 3), "--requests", str(budget)]
        if checkpoint:
            command.extend(["--memory", "checkpoint", "--memory-trigger-groups", "8", "--memory-keep-groups", "2"])
        if stored:
            (root / "store").mkdir(mode=0o700)
            command.extend(["--store", root / "store"])
        if reader:
            model, name, template = reader
            model.reset()

        def respond(body, turn):
            if turn == 1:
                (work / "first").unlink()
            if turn > count + 1:
                raise ValueError("extra model call")
            if turn == count:
                check_index(body, paths, snapshot)
            if reader and turn >= count:
                return local_response(model, template, body)
            text = choose(body)
            if turn < count:
                expected = propose("read_file", dict(path=paths[turn], offset=0, length=4096))
            elif turn == count and (not named or text.startswith("<tool_call>")):
                expected = propose("read_evidence", dict(source_revision=3 * snapshot + 1, record=3))
            else:
                expected = code + "/" + paths[-1]
            if text != expected:
                raise ValueError(f"unexpected response at turn {turn}")
            return dict(text=text), None

        result = interact(command + ["--", task], respond, True)
        trace = result["trace"]
        shared = sum(len(commonprefix([a["request"], b["request"]]).encode())
                     for a, b in zip(trace, trace[1:]))
        fields = dict(s.split("=", 1) for s in result["diagnostic"].split() if "=" in s)
        archived = int(fields.get("archived_records", 0))
        ok = (len(trace) == budget and not result["error"] and fields.get("host_api") == "0" and
              archived == (3 * ((budget - 3) // interval * interval) if stored else 0) and
              fields.get("model_http_attempts") == str(budget) and
              fields.get("main_dispatches") == str(budget) and fields.get("summary_dispatches") == "0" and
              fields.get("memory_error") == ("budget" if short else "none"))
        if short:
            ok = ok and result["exit"] == 1 and not result["answer"]
        else:
            ok = (ok and result["exit"] == 0 and fields.get("host_error") == "0" and
                  result["answer"] == code + "/" + paths[-1])
        details = token_prefix(trace, tokenizer) if tokenizer else {}
        if named and len(trace) > count:
            _, view, _ = evidence(json.loads(trace[count]["request"]))
            selected = [s["excerpt"] for s in view["states"] if "excerpt" in s]
            details["selected"] = selected == [f"CONFIG_VALUE={code}\n"]
            ok = ok and details["selected"]
        if reader:
            # A second tool proposal alone is insufficient evidence of retrieval.
            recovered = False
            if len(trace) == count + 2:
                _, _, raw = evidence(json.loads(trace[-1]["request"]))
                recovered = (raw[-1]["status"] == "ok" and
                             json.loads(raw[-1]["output"]).get("path") == "first")
            ok = ok and (named or recovered)
            details.update(model=name, recovered=recovered, answer=result["answer"], error=result["error"],
                           predictions=[{k: v for k, v in row.items() if k != "request"} for row in trace[count:]])
        return dict(storage="sqlite" if stored else "ram", mode="checkpoint" if checkpoint else "decision",
                    files=count, width=width, variant=code, scenario=scenario,
                    budget=budget, calls=len(trace), request_bytes=sum(t["bytes"] for t in trace),
                    peak_request_bytes=max((t["bytes"] for t in trace), default=0), shared_prefix_bytes=shared,
                    archived=archived, host_error=fields.get("host_error"),
                    memory_error=fields.get("memory_error"), expected=ok, **details)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("peer", type=Path)
    parser.add_argument("--store", action="store_true")
    parser.add_argument("--checkpoint", action="store_true", help="append between 8/2 historical snapshots")
    parser.add_argument("--files", type=int, default=200)
    optional = parser.add_mutually_exclusive_group()
    optional.add_argument("--model", type=Path, help="use a local reader for lookup and final answer only")
    optional.add_argument("--tokenizer", type=Path, help="measure prompt tokens with a pinned local GGUF")
    args = parser.parse_args()
    minimum = 9 if args.checkpoint else 8
    if not minimum <= args.files <= 1000:
        parser.error(f"choose {minimum} to 1000 files")
    if args.model:
        reader = load_reader(args.model, 32768)
        for scenario in ("lookup", "named"):
            for code in ("AMBER", "IVORY"):
                row = run(args.peer.resolve(), args.store, args.files, 4096, code, scenario,
                          reader=reader, checkpoint=args.checkpoint)
                print(json.dumps(row), flush=True)
        return 0
    # Tokenization needs no inference context. Allocate just one local batch.
    tokenizer = load_reader(args.tokenizer, 512) if args.tokenizer else None
    failed = False
    for width, code, scenario in [(64, "left", "lookup"), (4096, "left", "lookup"),
                                  (4096, "right", "lookup"), (4096, "left", "short"),
                                  (4096, "AMBER", "named"), (4096, "IVORY", "named")]:
        row = run(args.peer.resolve(), args.store, args.files, width, code, scenario,
                  tokenizer=tokenizer, checkpoint=args.checkpoint)
        print(json.dumps(row), flush=True)
        failed |= not row["expected"]
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
