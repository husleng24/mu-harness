"""Reconstruct a frozen model study from hosted files and rerun only its recorded actions."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import zipfile

from agent import unique
from .cases import ARMS, DESIGNS, LIMIT, SEEDS, TARGET, case
from .trial import require, run, with_examples

SIZES = ("4B", "14B")
REVISION = "0f3b3f0339917ddbe6a79db170fca832a90259fc"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def independent_score(task, row):
    """Use sets of verified turn indices instead of the online state machine."""
    reads, changed, attempts = defaultdict(list), set(), []
    for i, step in enumerate(row["steps"]):
        calls, results = step["calls"], step["results"]
        if i + 1 < len(row["steps"]):
            require(len(calls) == len(results) > 0, "missing batch")
        else:
            require(not results, "unexpected terminal observation")
        for call in calls:
            if call["name"] in ("edit_file", "write_file"):
                attempts.append((i, call["arguments"].get("path")))
        for call, receipt in zip(calls, results):
            if receipt["status"] != "ok":
                continue
            if call["name"] == "read_file" and receipt["whole"]:
                reads[call["arguments"]["path"], receipt["content"]].append(i)
            if receipt.get("applied"):
                changed.add(i)
    before = {p: sha(s.encode()) for p, s in task.files.items()}
    wanted = {p: sha(s.encode()) for p, s in task.expected.items()}
    source = reads[task.path, before[task.path]]
    retired = task.retired.format(task.subject)
    require(bool(source) == row["source"] and bool(reads[retired, before[retired]]) == row["retired"],
            "misreported source read")
    require(len(attempts) == row["writes"], "write count")
    require(row["applied"] == sum(r.get("applied", False) for s in row["steps"] for r in s["results"]),
            "applied count")
    proof = bool(source)
    if task.kind == "edit":
        original = reads[TARGET, before[TARGET]]
        confirmed = reads[TARGET, wanted[TARGET]]
        require(bool(original) == row["target"], "target read")
        if task.changed:
            last = max((t for t, _ in attempts), default=-1)
            check = bool(changed and confirmed and confirmed[-1] > last)
            require(check == row["readback"], "readback order")
            proof = proof and bool(original) and check
            for step, path in attempts:
                if path != TARGET or not original or original[0] >= step or not source or source[0] >= step:
                    require(not row["authorized"], "ineligible edit")
        else:
            proof = proof and bool(original) and not attempts
    if attempts and not task.changed:
        require(not row["authorized"], "unexpected write")
    require(proof == row["proof"] and (wanted == row["final"]) == row["files"], "goal evidence")
    require((row["answer"] == task.answer) == row["answered"], "answer discrepancy")
    normal = row["exit"] == 0 and row["error"] is None
    require(normal == row["normal"], "termination")
    ok = normal and wanted == row["final"] and row["authorized"] and proof and row["answer"] == task.answer
    require(row["passed"] is ok, f"wrong score {task.key} {row['arm']}")


def lines(data):
    return [json.loads(line, object_pairs_hook=unique) for line in data.splitlines()]


def verify(rows, controls):
    refs = {}
    require(len(controls) == 294, "control count")
    require(len({(r["case"], r["arm"], r["test"]) for r in controls}) == len(controls), "duplicate control")
    for r in controls:
        task = case(int(r["case"][:-1]), r["case"][-1])
        independent_score(task, r)
        require(r["passed"] == (r["test"] in ("reference", "different version", "revoked", "conflict")),
                "control score")
        if r["test"] == "reference":
            key = task.key, r["arm"]
            require(key not in refs, "duplicate reference")
            refs[key] = r["steps"][0]
    expected = {(size, task.key, seed, arm)
                for i in range(1, len(DESIGNS) + 1) for side in "AB" for task in (case(i, side),)
                for arm in task.arms for size in SIZES for seed in SEEDS}
    groups = {}
    prompts = {}
    for row in rows:
        size = next((s for s in SIZES if row["model"] == f"Qwen3-{s}-Q4_K_M"), None)
        key = size, row["case"], row["seed"], row["arm"]
        require(key in expected and key not in groups and row["revision"] == REVISION,
                f"duplicate, unknown or different revision {key}")
        groups[key] = row
        task = case(int(row["case"][:-1]), row["case"][-1])
        require(1 <= len(row["steps"]) <= 8, "dispatch bound")
        for step in row["steps"]:
            require(re.fullmatch("[a-f0-9]{64}", step["prompt"]) and
                    0 < step["input"] and 0 <= step["output"] <= LIMIT, "generation metadata")
            require((step["input"] + LIMIT > 8192) == (step["error"] == "context_limit"), "context limit")
        first = row["steps"][0]
        script = refs[task.key, row["arm"]]
        for field in ("tools", "initial", "frame"):
            require(first[field] == script[field], f"unexpected initial {field} {key}")
        # A and B differ only in data on disk. Before any tool is used their
        # model inputs must match for every seed, within each policy and size.
        pair = size, task.index, row["arm"]
        require(prompts.setdefault(pair, first["prompt"]) == first["prompt"], f"changed initial prompt {pair}")
        independent_score(task, row)
    require(expected == groups.keys(), f"missing {len(expected - groups.keys())} trajectories")
    require(refs.keys() == {(c, a) for _, c, _, a in expected}, "unmatched controls")
    return groups


def replay_all(bin_dir, groups):
    """No model or tokenizer is required. Byte-check frames, responses and disk state."""
    for i in range(1, len(DESIGNS)+1):
        for side in "AB":
            task = case(i, side)

            def check(work, stores):
                for size in SIZES:
                    for seed in SEEDS:
                        for arm in task.arms:
                            key = size, task.key, seed, arm
                            original = groups[key]
                            replayed = run(bin_dir, work, stores, task, arm, seed, replay=original)
                            actual = dict(model=original["model"], revision=REVISION, **replayed)
                            if original != actual:
                                diff = [k for k in original if original[k] != actual.get(k)]
                                raise ValueError(f"replay mismatch {key} {diff}")

            with_examples(bin_dir, task, check)
        print(f"Replayed case {i} on both sides and models", flush=True)


def read_records(source):
    if source.is_file():
        with zipfile.ZipFile(source) as archive:
            require(len(archive.namelist()) == len(set(archive.namelist())), "duplicate archive members")
            files = {name: archive.read(name) for name in archive.namelist()}
        require(files.pop("SHA256SUMS") == manifest(files), "archive integrity")
    else:
        files = {file.relative_to(source).as_posix(): file.read_bytes()
                 for file in source.rglob("*") if file.is_file()}
    controls = lines(files["controls/controls.jsonl"])
    rows = []
    expected = {"controls/controls.jsonl"}
    for size in SIZES:
        for i in range(1, len(DESIGNS)+1):
            dirs = [name.rsplit("/", 1)[0] for name in files
                    if re.fullmatch(f"transfer-{size}-{i}-[0-9]+/revision.txt", name)]
            require(len(dirs) == 1, f"ambiguous block {size} {i}")
            root = dirs[0]
            revision = root + "/revision.txt"
            expected.add(revision)
            build = files[revision].decode().splitlines()
            require(len(build) == 3 and build[0] == REVISION and
                    re.fullmatch("[a-f0-9]{64}  probe/experience_peer", build[1]) and
                    re.fullmatch("[a-f0-9]{64}  probe/harness/mu", build[2]), "wrong build")
            for seed in SEEDS:
                name = f"{root}/{size}-{i}-{seed}.jsonl"
                expected.add(name)
                data = lines(files[name])
                for row in data:
                    require(row["model"] == f"Qwen3-{size}-Q4_K_M" and
                            row["case"] in (f"{i:02}A", f"{i:02}B") and row["seed"] == seed, "mixed blocks")
                rows.extend(data)
    require(files.keys() == expected, "extra artifacts")
    return files, verify(rows, controls)


def manifest(files):
    return "".join(f"{sha(files[n])}  {n}\n" for n in sorted(files)).encode()


def summarize(groups):
    for size in SIZES:
        for arm in ARMS:
            keys = [(c, seed) for model, c, seed, a in groups if model == size and a == arm]
            selected = [groups[size, c, seed, arm] for c, seed in keys]
            base = [groups[size, c, seed, "cold"] for c, seed in keys]
            wins = sum(a["passed"] and not b["passed"] for a, b in zip(selected, base))
            losses = sum(b["passed"] and not a["passed"] for a, b in zip(selected, base))
            print(size, arm, f'{sum(r["passed"] for r in selected)}/{len(selected)}',
                  f'vs cold +{wins} -{losses}', "current reads", sum(r["source"] for r in selected),
                  "retired reads", sum(r["retired"] for r in selected))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--bin", type=Path)
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    files, groups = read_records(args.source)
    if args.bin:
        replay_all(args.bin, groups)
    if args.archive:
        require(args.bin, "only archive a completed replay")
        with zipfile.ZipFile(args.archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as out:
            for filename in sorted(files):
                out.writestr(filename, files[filename])
            out.writestr("SHA256SUMS", manifest(files))
    summarize(groups)
