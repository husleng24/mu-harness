"""Measure exact visible lines, without asking a model to interpret them."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import tempfile

from agent import interact
from paired import compact
from repository import digest, propose
from workspace import evidence

PATTERNS = {
    "constant": r"\bMU_[A-Z0-9_]+\b",
    "type": r"\bmu_[A-Za-z0-9_]+_t\b",
    "function": r"\b(mu_[A-Za-z0-9_]+)[ \t]*\(",
    "plain": r"\b([A-Za-z][A-Za-z0-9]{3,})[ \t]*\(",
}


def lines(content, offset, more):
    if offset:
        content = content.partition("\n")[2]
    if more:
        content = content[:content.rfind("\n")+1]
    # The adapter uses LF as the boundary. Python splitlines also treats an
    # isolated CR, a form feed and several Unicode separators as line breaks.
    parts = content.split("\n")
    return [line + "\n" for line in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def samples(path, data):
    for offset in range(0, len(data), 4096):
        content = data[offset:offset+4096].decode("utf-8")
        whole = lines(content, offset, offset+4096 < len(data))
        for group, regex in PATTERNS.items():
            found = set(re.findall(regex, "".join(whole))) - {"while", "switch", "sizeof", "return"}
            if not found:
                continue
            name = min(found, key=lambda s: digest(f"{path}/{offset}/{s}".encode()))
            want = "".join(line for line in whole if name in re.findall(r"[A-Za-z0-9_]+", line))
            if not want:
                raise ValueError("No complete line")
            if group == "plain":
                yield offset, name, group, want, False
                yield offset, name, "quoted", want, True
            else:
                yield offset, name, group, want, False


def probe(peer, work, mode, path, offset, query, expected):
    task = "在首次读到的范围里查找 " + query + " 的原文。"
    calls = [(path, offset, 4096), ("noise.c", 0, 4096), ("recent1", 0, 160), ("recent2", 0, 160)]
    seen = {}

    def step(body, i):
        if i < len(calls):
            p, start, n = calls[i]
            return dict(text=propose("read_file", dict(path=p, offset=start, length=n))), None
        _, view, raw = evidence(body)
        if any(r["status"] != "ok" for r in raw):
            raise ValueError("Failed observation")
        if view:
            row, = [r for r in view["states"] if r["key"] == f"read_file {path} @{offset}+4096"]
            if row["record"] != 3 or row["applicability"] != "unknown":
                raise ValueError("Incorrect reference")
            if "excerpt" in row:
                if row["excerpt"] != expected or " text=" in row["last"]:
                    raise ValueError((path, offset, query, row))
                seen["source"] = "excerpt"
            elif " text=" in row["last"]:
                seen["source"] = "full"
                seen["body"] = row["last"].split(" text=", 1)[1]
            else:
                seen["source"] = "reference"
        else:
            item = json.loads(raw[0]["output"])
            if item["path"] != path or item["offset"] != offset:
                raise ValueError("Incorrect raw range")
            seen.update(source="raw", body=item["content"])
        return dict(text="DONE"), None

    trial = interact([peer, work, mode, task, "5"], step, True)
    statuses = re.findall(r"^activity .*?observed .*?status=(\w+)", trial["diagnostic"], re.M)
    if (trial["exit"] or trial["answer"] != "DONE" or len(trial["trace"]) != 5
            or statuses != ["ok"] * len(calls)):
        raise ValueError(trial["diagnostic"])
    if "body" in seen and seen.pop("body") != (work/path).read_bytes()[offset:offset+4096].decode():
        raise ValueError("Modified raw text")
    requests = [t["request"] for t in trial["trace"]]
    return dict(**seen, bytes=sum(t["bytes"] for t in trial["trace"]),
                wire=[digest(body.encode()) for body in requests]), requests


def check_changes(before, after, selected):
    """Verify the entire request, allowing exactly the two declared changes."""
    for i, (old, new) in enumerate(zip(before, after)):
        if i < 3:
            body = json.loads(old)
            if body["tools"].pop()["name"] != "read_evidence" or compact(body) != new:
                raise ValueError("Unexpected pre-projection change")
        elif not selected:
            if old != new:
                raise ValueError("Control or complete observation changed")
        else:
            body = json.loads(new)
            msg = body["input"][-1]
            frame = json.loads(msg["content"])
            view = json.loads(frame["derived_summary"])
            for row in view["states"]:
                row.pop("excerpt", None)
            frame["derived_summary"] = compact(view)
            msg["content"] = compact(frame)
            if compact(body) != old:
                raise ValueError("Projection changed beyond the optional excerpts")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "before", "after", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    totals = Counter()
    with tempfile.TemporaryDirectory() as folder, args.output.open("x", encoding="utf-8") as dest:
        work = Path(folder)
        (work/"noise.c").write_bytes((args.source/"adapters/tools/process.c").read_bytes())
        for name in ("recent1", "recent2"):
            (work/name).write_text(name)
        for prefix in ("include", "app", "adapters", "mukernel"):
            for file in sorted((args.source/prefix).rglob("*.[ch]")):
                data, path = file.read_bytes(), str(file.relative_to(args.source))
                totals["files"] += 1
                totals["ranges"] += (len(data)+4095)//4096
                (work/path).parent.mkdir(parents=True, exist_ok=True)
                (work/path).write_bytes(data)
                for offset, name, group, want, quote in samples(path, data):
                    query = f"`{name}`" if quote else name
                    outputs, requests = {}, {}
                    for key, peer, mode in (("before", args.before, "default"), ("after", args.after, "default"),
                                            ("keep", args.after, "keep")):
                        outputs[key], requests[key] = probe(peer, work, mode, path, offset, query, want)
                        row = outputs[key]
                        totals[key+"_"+row["source"]] += 1
                        totals[key+"_bytes"] += row["bytes"]
                        if group != "plain":
                            totals[key+"_eligible_visible"] += row["source"] != "reference"
                            totals[key+"_eligible_bytes"] += row["bytes"]
                    selected = group != "plain" and outputs["before"]["source"] != "full"
                    check_changes(requests["before"], requests["after"], selected)
                    print(compact(dict(group=group, query=query, path=path, offset=offset, expected=digest(want.encode()),
                                       sample=digest(data), **outputs)), file=dest)
    print(compact(totals))


if __name__ == "__main__":
    main()
