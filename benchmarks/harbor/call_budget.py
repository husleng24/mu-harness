"""Reproduce the public, fixed-model call distribution used to size the long probe."""
import argparse
import csv
import hashlib
import io
import itertools
import json
import math
from pathlib import Path
import statistics
from urllib.request import urlopen

# Harness Leaderboard v0.1.18. A later bucket revision must not silently
# replace a reference cohort or include infrastructure refills twice.
SPACE = "https://huggingface.co/spaces/harness-hub/harness-leaderboard/raw/7c507ffbe0700ee599ac9b8658baa696bcccca1e/"
BUCKET = "https://huggingface.co/buckets/harness-hub/harness-leaderboard/resolve/"
TASKS = "e831d42e76e37a506683b833cb35b9a34341e9306c9d0caa955eb0bbbffde612"
TRIALS = {
    "terminal-bench-2.1": {
        "claude-code": "ae2a0354b378f413f21f8e4ff7ded0aff0a76b24ba80ea3459a81ce1e77f409d",
        "codex": "1f12285ecce877813a137349fe04a67431af8464449d147ed600b2e67754bdf0",
        "pi": "d615125e0db8f82f0415d7b35a43bb2bfa6b7c28cfd614109216803f6edde69a",
    },
    "deep-swe": {
        "claude-code": "5bd496ef381b7da7791556cd7d33f503e4b6e4abe228032a0ed0a91c1cc47f06",
        "codex": "b8c166d18c4024c6fa2b67c0ab24bcc007fed0502d7db981a7077b9125de6c19",
        "pi": "100b377d26c2e025c7b99011057d5604b53d2aeb4fb38d124940b6b880ebe007",
    },
}


def load(path, url, digest, fetch):
    if fetch and not path.exists():
        with urlopen(url, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"public snapshot changed for {path.name}")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as output:
            output.write(data)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"incorrect digest for {path}")
    return data.decode()


def scored(source, agent, suite, tasks):
    rows = [r for r in csv.DictReader(io.StringIO(source)) if r["verdict"] in ("pass", "fail")]
    wanted = set(itertools.product(tasks, ["1", "2", "3"]))
    for row in rows:
        if (row["model"] != "deepseek-ai/DeepSeek-V4.1-Flash" or row["effort"] != "high" or
                row["benchmark"] != suite or row["harness"] != agent):
            raise ValueError("mixed setup")
        wanted.remove((row["task"], row["attempt"]))
    if wanted:
        raise ValueError("missing scored attempt")
    return rows


def report(suite, agent, rows, smoke):
    calls = sorted(int(r["calls"]) for r in rows if r["calls"])
    successes = [r for r in rows if r["verdict"] == "pass"]
    passed = [int(r["calls"]) for r in successes if r["calls"]]
    print(json.dumps(dict(suite=suite, agent=agent, scored=len(rows), passes=len(successes), measured=len(calls),
                          smoke_passes={task: sum(r["task"] == task for r in successes) for task in smoke},
                          smoke_success_calls={task: sorted(int(r["calls"]) for r in successes
                                                           if r["task"] == task and r["calls"]) for task in smoke},
                          median=statistics.median(calls), p90=calls[math.ceil(.9 * len(calls)) - 1],
                          measured_passes=len(passed), pass_median=statistics.median(passed),
                          passes_over_20=sum(n > 20 for n in passed),
                          passes_over_256=sum(n > 256 for n in passed))))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--fetch", action="store_true", help="download missing public files only")
    args = parser.parse_args()
    manifest = load(args.directory / "benchmarks.json", SPACE + "hlb/data/benchmarks.json", TASKS, args.fetch)
    for suite, agents in TRIALS.items():
        config = json.loads(manifest)["benchmarks"][suite]
        print(json.dumps(dict(suite=suite, commit=config["commit"], smoke=config["subsets"]["smoke"])))
        all_rows = []
        for agent, digest in agents.items():
            path = f"results/{agent}/DeepSeek-V4.1-Flash_high/{suite}/trials.csv"
            source = load(args.directory / path, BUCKET + path + "?download=true", digest, args.fetch)
            rows = scored(source, agent, suite, config["subsets"]["full"])
            report(suite, agent, rows, config["subsets"]["smoke"])
            all_rows.extend(rows)
        report(suite, "pooled", all_rows, config["subsets"]["smoke"])


if __name__ == "__main__":
    main()
