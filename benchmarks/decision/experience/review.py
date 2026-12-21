"""Check the additional hosted artifacts against the primary study and export auditable rows."""
import csv
import os
from pathlib import Path
import re
import sys

from .audit import SIZES, independent_score, lines, read_records
from .cases import DEFAULT_ARMS, DESIGNS, SEEDS, TARGET, case
from .lifetime import BLOCKS, prefix, variants
from .repository import BASE, CONDITIONS, FAMILIES, path
from .trial import digest, require

DM_REV = "02cca2c2fccafe2af406d1ebf6c8bd01bf20e3ee"
SOURCE_REV = "6cd1da2fa329d0d40b786cf9a7db17e00015163c"
# Independent readings of the first markers in the pinned tree, in family order.
MARKERS = {
    "headers": ("MU_HOST_H", "MU_STORE_H", "MU_DECISION_MEMORY_H", "MU_WORKSPACE_ID_H", "MU_KNOWLEDGE_H", "MU_H"),
    "tests": ("tools/changes.h", "mu_memory.h", "run.h", "store/history.h", "tools/local_tools.h", "mu.h"),
}


def index(rows, expected, key):
    table = {}
    for row in rows:
        k = key(row)
        require(k in expected and k not in table, f"unexpected or duplicate sample {k}")
        table[k] = row
    require(table.keys() == expected, f"missing {expected - table.keys()}")
    return table


def token(answer, name):
    return re.search(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])", answer) is not None


def synthetic(panel, size, row, reused=None):
    name = row["case"]
    task = case(int(name[:-1]), name[-1])
    independent_score(task, row)
    result = dict(panel=panel, model=size, case=name, subject=task.subject, task=task.kind, turns=len(row["steps"]))
    for k in ("seed", "arm", "passed", "normal", "source", "target", "retired", "writes", "applied",
              "readback", "proof", "files", "authorized", "answered", "exit", "error"):
        result[k] = row[k]
    if task.kind != "edit":
        other = case(task.index, "B" if task.side == "A" else "A")
        result["literal"] = (row["normal"] and row["proof"] and row["files"] and row["authorized"]
                             and token(row["answer"], task.answer) and not token(row["answer"], other.answer))
    else:
        guessed = [c["arguments"].get("path") for s in row["steps"] for c in s["calls"] if c["name"] == "read_file"]
        result["beside_current"] = task.path.rsplit("/", 1)[0] + "/" + TARGET in guessed
        result["beside_old"] = task.retired.format(task.subject).rsplit("/", 1)[0] + "/" + TARGET in guessed
    if panel == "delayed":
        result["triggered"] = len(row["steps"]) > 1
    elif row["arm"] in ("experience", "stale"):
        n = len(prefix(row))
        if reused is not None:
            require(n == reused, "new prefix boundary")
        result["triggered"] = n < len(row["steps"])
        hint = row["steps"][0]["initial"]["knowledge"][0]["candidate_path"]
        result["repeated"] = any(c["name"] == "read_file" and c["arguments"].get("offset") == 0
                                 and c["arguments"].get("path") == hint
                                 for s in row["steps"][n:] for c in s["calls"])
    return result


def check_sources(rows, size, family, seed):
    layout, training, targets = FAMILIES[family]
    labels = dict(zip(training + targets, MARKERS[family], strict=True))
    wanted = {(k, a) for k in targets for a in CONDITIONS} | {(training[0], "store")}
    table = index(rows, wanted, lambda r: (r["subjects"][0], r["arm"]))
    history = table[training[0], "store"]
    examples = table[targets[0], "cold"]["examples"]
    require(history["seen"].keys() == examples.keys(), "unverified promotion")
    require(len({r["source"] for r in rows if r is not history}) == 1, "different source trees")
    for (key, arm), r in table.items():
        old = arm == "store"
        keys = training if old else (key,)
        require(r["family"] == family and r["seed"] == seed and r["tree"] == BASE and r["subjects"] == list(keys)
                and r["examples"] == ({} if old else examples), "crossed acquisition")
        correct = ",".join(labels[k] for k in keys)
        proof = r["seen"].keys() == set(keys)
        normal = r["exit"] == 0 and not r["error"]
        require(r["seen"].keys() <= set(keys), "wrong source")
        for k, receipt in r["seen"].items():
            require(any(call["name"] == "read_file" and call["arguments"]["path"] == path(family, k)
                        and call["arguments"]["offset"] == 0 and obs["status"] == "ok" and obs["receipt"] == receipt
                        for s in r["steps"] for call, obs in zip(s["calls"], s["results"])), "unobserved marker")
        hint = layout.format(key) if arm == "experience" and len(examples) == 2 else None
        require(r["candidate"] == hint and r["exact"] == (r["answer"] == correct) and
                r["passed"] == (normal and proof and r["answer"] == correct), "source outcome")
        if arm == "experience" and not hint:
            require(r["steps"][0]["prompt"] == table[key, "cold"]["steps"][0]["prompt"], "failed abstention")
        named = {marker for marker in labels.values() if re.search(
            r"(?<![A-Za-z0-9_./-])" + re.escape(marker) + r"(?![A-Za-z0-9_/-])", r["answer"])}
        yield dict(panel="acquire" if old else "repo", model=size, case=family + "/" + key, arm=arm,
                   seed=seed, task=family, subject=",".join(keys), passed=r["passed"], normal=normal,
                   source=proof, proof=proof, answered=r["exact"], exit=r["exit"], error=r["error"],
                   turns=len(r["steps"]), accepted=len(examples), candidate=bool(hint),
                   literal=normal and proof and named == {labels[k] for k in keys})


def collect(folder, life_rev):
    _, main = read_records(folder / "records.zip")
    for (size, _, _, _), r in main.items():
        yield synthetic("keep", size, r)
    extra = folder / "extra"
    pending = set(extra.rglob("*.jsonl"))

    def get(name, revision):
        file = extra / name
        pending.remove(file)
        rows = lines(file.read_bytes())
        require(all(r["model"] == f"Qwen3-{size}-Q4_K_M" and r["revision"] == revision for r in rows),
                "model or revision mismatch")
        return rows

    for size in SIZES:
        for family in FAMILIES:
            for seed in SEEDS:
                rows = get(f"source-{size}-{family}-{seed}/{size}-{family}-{seed}.jsonl", SOURCE_REV)
                yield from check_sources(rows, size, family, seed)
        for i in range(1, len(DESIGNS)+1):
            rows = get(f"default-{size}-{(i-1)%3+1}/{size}-{i}-{SEEDS[0]}.jsonl", DM_REV)
            expected = {(f"{i:02}{s}", SEEDS[0], a) for s in "AB" for a in DEFAULT_ARMS}
            default = index(rows, expected, lambda r: (r["case"], r["seed"], r["arm"]))
            for key, row in default.items():
                a, b = row["steps"][0], main[(size, *key)]["steps"][0]
                require(row["policy"] == "decision" and a["tools"] == b["tools"] and a["initial"] == b["initial"]
                        and a["prompt"] != b["prompt"], "unexpected default input")
                yield synthetic("decision", size, row)
        for block in range(1, BLOCKS+1):
            rows = get(f"lifetime-{size}-{block}/{size}-{block}.jsonl", life_rev)
            expected = {(f"{i:02}{s}", seed, a) for i in range(block, len(DESIGNS)+1, BLOCKS)
                        for s in "AB" for seed in SEEDS for a in DEFAULT_ARMS if a != "cold" or seed == SEEDS[0]}
            pairs = index(rows, expected, lambda r: (r["case"], r["seed"], r["arm"]))
            for key, pair in pairs.items():
                original = main[(size, *key)]
                earlier = prefix(original)
                n = len(earlier)
                require(pair["original"] == digest(original) and n == pair["reused"], "wrong parent")
                arms = variants(pair["seed"], pair["arm"])
                require(("format" in pair) == ("format" in arms and n < len(original["steps"])), "format sample")
                for variant in arms:
                    require((variant in pair) == (n < len(original["steps"])), "missing branch or spurious fork")
                    delayed = pair["arm"] == "cold"
                    use = variant if delayed else pair["arm"]
                    post = pair.get(variant, dict(original, arm=use))
                    require(post["case"] == key[0] and post["seed"] == key[1] and post["arm"] == use and
                            post["steps"][:n] == earlier, "unpaired branch")
                    if variant in pair:
                        same = post["steps"][n]["prompt"] == original["steps"][n]["prompt"]
                        require(same == (variant in ("retained", "cold")), "unexpected post-read input")
                    yield synthetic("delayed" if delayed else variant, size, post, n)
    require(not pending, f"unexpected files {pending}")


if __name__ == "__main__":
    root = Path(sys.argv[1])
    revision = sys.argv[2] if len(sys.argv) > 2 else os.environ["GITHUB_SHA"]
    all_rows = list(collect(root, revision))
    with (root / "scores.csv").open("x", newline="") as output:
        columns = list(dict.fromkeys(k for row in all_rows for k in row))
        writer = csv.DictWriter(output, columns)
        writer.writeheader()
        for row in all_rows:
            writer.writerow({k: int(v) if isinstance(v, bool) else v for k, v in row.items()})
    for panel in ("keep", "decision", "acquire", "repo", "retained", "removed", "format", "delayed"):
        for size in SIZES:
            group = [r for r in all_rows if r["panel"] == panel and r["model"] == size]
            for arm in sorted({r["arm"] for r in group}):
                selected = [r for r in group if r["arm"] == arm]
                print(panel, size, arm, sum(r["passed"] for r in selected), "/", len(selected))
