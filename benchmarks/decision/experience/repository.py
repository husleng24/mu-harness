"""Can an agent acquire useful examples on a frozen public source tree?"""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from agent import load_reader, unique
from paired import compact
from .cases import SEEDS, tool
from .trial import command, digest, drive, latest, manage, require, snapshot

BASE = "2d948c183605b31adee3a1b7b8d7ebaa3362ee9e"
# The last subject in each family is an actual exception to the convention.
FAMILIES = {
    "headers": ("include/mu_{}.h", ("host", "store"), ("decision", "workspace_id", "knowledge", "kernel")),
    "tests": ("tests/test_{}.c", ("changes", "memory"), ("run_memory", "history", "discovery", "kernel")),
}
EXCEPTIONS = {"headers": "include/mu.h", "tests": "tests/test_mukernel.c"}
CONDITIONS = ("cold", "experience", "examples", "direct")


def path(family, key):
    return EXCEPTIONS[family] if key == "kernel" else FAMILIES[family][0].format(key)


def marker(family, text):
    pattern = r'^#ifndef\s+(\w+)\b' if family == "headers" else r'^#include\s+"([^"]+)"'
    return re.search(pattern, text, re.M)


def instruction(family, subjects):
    what, answer = (("the public C header", "its #ifndef guard name") if family == "headers" else
                    ("the C unit test source", "the path in its first double-quoted #include, without quotes"))
    order = " Join the answers with one comma in that order, no spaces." if len(subjects) > 1 else ""
    return (f"For each of these components ({', '.join(subjects)}), locate {what} and use read_file "
            f"to inspect the start of the file (offset 0, length 512 suffices). Return only {answer}.{order}")


def episode(bin_dir, work, store, family, subjects, arm, admitted, seed, reader, replay, partial, intervention=None):
    task = instruction(family, subjects)
    targets = {path(family, k): k for k in subjects}
    text = {p: (work / p).read_text() for p in targets}
    expected = ",".join(marker(family, text[p]).group(1) for p in targets)
    mode = arm if arm in ("experience", "store") else "cold"
    cmd = command(bin_dir, work, task, mode, store, subjects[0], family)
    candidate = FAMILIES[family][0].format(subjects[0]) if arm == "experience" and len(admitted) == 2 else None
    seen = {}

    def project(body):
        for call, obs in latest(body):
            if call["name"] != "read_file" or obs["status"] != "ok":
                continue
            data = json.loads(obs["output"])
            name, content = data["path"], data["content"]
            if name in targets and data["offset"] == 0:
                require(text[name].startswith(content), "read differs from source")
                # A partial identifier at the end of a short range is not evidence.
                hit = marker(family, content)
                if hit and hit.group(1) == marker(family, text[name]).group(1) and targets[name] not in seen:
                    seen[targets[name]] = digest(obs["output"])
        user = dict(task=task, workspace_rules=None)
        if candidate:
            user["knowledge"] = [dict(kind="experience", source="previous read_file examples",
                                      verified=False, candidate_path=candidate)]
        require(json.loads(body["input"][1]["content"]) == user, "unexpected source attachment")
        if arm == "direct":
            user["knowledge"] = [dict(candidate_path=next(iter(targets)))]
        elif arm == "examples" and admitted:
            user["knowledge"] = [dict(subject=k, previous_path=path(family, k)) for k in admitted]
        else:
            return body
        shown = deepcopy(body)
        shown["input"][1]["content"] = compact(user)
        return shown

    plan = None
    if not reader and replay is None:
        reads = [tool("read_file", path=p, offset=0, length=512) for p in targets]
        # Deliberately guess an exact answer without complete evidence in negative controls.
        plan = (reads[:-1] if partial and arm in ("store", "experience") else reads) + [expected]
    start = snapshot(work)
    steps, result = drive(cmd, project, seed, reader, plan, replay, intervention)
    require(snapshot(work) == start, "source modified")
    if mode == "experience":
        status = "candidate" if candidate else "insufficient"
        require("experience=" + status + "\n" in result["diagnostic"], "learner status")
    exact = result["answer"] == expected
    ok = (result["exit"] == 0 and not result["error"] and "fixture_denied" not in result["diagnostic"]
          and exact and seen.keys() == set(subjects))
    return dict(arm=arm, subjects=list(subjects), source=digest(start), steps=steps, seen=seen,
                candidate=candidate, answer=result["answer"], exact=exact, exit=result["exit"],
                error=result["error"], passed=ok)


def accept(cli, work, store, family, history):
    """The external verifier accepts only confirmed historical locations, never a guessed path."""
    records = [json.loads(s) for s in manage(cli, "export", store).splitlines()]
    manage(cli, "enable", store, work)
    admitted = {}
    for key in FAMILIES[family][1]:
        if key not in history["seen"]:
            continue
        record = next(r for r in records if r["kind"] == "observation" and r["published"] and
                      r["stream"] == 0 and r["status"] == "ok" and digest(r["body"]) == history["seen"][key])
        require(json.loads(record["body"])["path"] == path(family, key), "wrong evidence link")
        manage(cli, "remember", store, work, key, family, str(len(admitted)), "0",
               "--observation", str(record["run"]), str(record["record"]))
        admitted[key] = record["record"]
    return admitted


def study(args, reader, stream, saved, partial=False):
    family, seed = args.family, args.seed
    layout, training, targets = FAMILIES[family]
    old = set(path(family, k) for k in training)
    hidden = set(path(family, k) for k in targets)
    sources = {p.relative_to(args.tree).as_posix(): p.read_bytes() for directory in ("tests", "include")
               for p in (args.tree / directory).iterdir() if p.suffix in (".c", ".h") and p.is_file()}
    require(old.isdisjoint(hidden) and old | hidden <= sources.keys() and
            layout.format("kernel") not in sources, "corpus changed")
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], prefix="mu-exp-") as root, \
            tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], prefix="mu-store-") as data:
        work, store = Path(root), Path(data)
        for name in sorted(sources.keys() - hidden):
            file = work / name
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(sources[name])
        admitted = {}

        def collect(subjects, arm):
            original = next(saved) if saved is not None else None
            row = episode(args.bin, work, store, family, subjects, arm, admitted, seed, reader, original, partial)
            row.update(family=family, seed=seed, tree=BASE, examples=admitted.copy(),
                       model=reader[1] if reader else (original["model"] if original else "script"),
                       revision=original["revision"] if original else os.environ["GITHUB_SHA"])
            if original is not None:
                require(original == row, f"trace differs on {family} {subjects} {arm}")
            elif not reader:
                require(row["passed"] == (not partial or arm not in ("experience", "store")), "script score")
            print(json.dumps(row, sort_keys=True), file=stream, flush=True)
            print(family, seed, arm, subjects, len(row["seen"]), row["passed"], flush=True)
            return row

        history = collect(training, "store")
        admitted = accept(args.bin / "harness/mu", work, store, family, history)
        for name in sorted(hidden):
            (work / name).write_bytes(sources[name])
        for i, subject in enumerate(targets):
            start = (SEEDS.index(seed) + i) % len(CONDITIONS)
            rows = [collect((subject,), arm) for arm in CONDITIONS[start:] + CONDITIONS[:start]]
            require(len({r["steps"][0]["tools"] for r in rows}) == 1 and
                    len({r["source"] for r in rows}) == 1, "unequal comparison")
            if len(admitted) < 2:
                frames = {r["steps"][0]["frame"] for r in rows if r["arm"] in ("cold", "experience")}
                require(len(frames) == 1, "abstention changed the input")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bin", type=Path)
    parser.add_argument("tree", type=Path)
    parser.add_argument("family", choices=FAMILIES)
    parser.add_argument("seed", type=int, choices=SEEDS)
    parser.add_argument("output", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--model", type=Path)
    group.add_argument("--replay", type=Path)
    args = parser.parse_args()
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "hosted only")
    head = subprocess.check_output(["git", "-C", args.tree, "rev-parse", "HEAD"], text=True)
    require(head.strip() == BASE, "unexpected source checkout")
    reader = load_reader(args.model) if args.model else None
    if reader:
        require(reader[1] == "Qwen3-" + os.environ["SIZE"] + "-Q4_K_M", "wrong model")
    saved = None
    if args.replay:
        saved = iter(json.loads(s, object_pairs_hook=unique) for s in args.replay.read_text().splitlines())
    with args.output.open("x") as stream:
        study(args, reader, stream, saved)
        if saved is not None:
            require(next(saved, None) is None, "extra rows")
        elif not reader:
            study(args, reader, stream, None, partial=True)


if __name__ == "__main__":
    main()
