"""Give each Qwen the same three executed batches and fourth CLI request as Flash."""
import argparse
import os
from pathlib import Path

from agent import load_reader
from paired import compact
from .audit import SIZES, independent_score, lines
from .cases import SEEDS, case
from .flash import MODEL, packet, verify
from .review import synthetic, write_csv
from .role import BOUNDARY, CONDITIONS, exchange, present, recorded_calls, verify_continuations
from .trial import digest, require, run, with_examples

MODES = ("revision", *CONDITIONS)
BLOCKS = 4


def freeze(root, destination):
    originals = verify(root / "previous", MODEL)
    roles = verify_continuations(originals, root / "roles", MODEL)
    controls = verify_continuations(originals, root / "metadata", MODEL, roles)
    parents = {r["parent"] for r in controls}
    # Include every observed version-control fork, independently of how any
    # continuation turned out. No answer or later action goes into the prompt.
    with destination.open("x") as stream:
        for row in roles + controls:
            if row["parent"] in parents:
                print(compact(row), file=stream)


def groups(path):
    found = {}
    for row in lines(path.read_bytes()):
        group = found.setdefault((row["case"], row["arm"]), {})
        mode = row["condition"]
        require(row["model"] == MODEL and mode not in group, "duplicate or wrong reader")
        group[mode] = row
    require(len(found) == 24 and all(g.keys() == set(MODES) for g in found.values()), "incomplete forks")
    for i, key in enumerate(sorted(found)):
        rows = found[key]
        require(len({r["parent"] for r in rows.values()}) == 1 and
                len({digest(r["steps"][:BOUNDARY]) for r in rows.values()}) == 1, "unmatched histories")
        order = MODES[i % len(MODES):] + MODES[:i % len(MODES)]
        yield i % BLOCKS + 1, [rows[m] for m in order]


def generate(binary, task, work, stores, reference, reader):
    history = reference["steps"]
    mode = reference["condition"]

    def inspect(body, turn):
        if turn < BOUNDARY:
            return body, dict(native_event=recorded_calls(history[turn]["calls"], turn), error=None)
        if mode == "text":
            # Use the new C constructor directly, without altering its output.
            base = dict(body, input=body["input"][:-1])
            require(body == present(base, exchange(base), mode), "different C presentation")
        else:
            body = present(body, exchange(body), mode)
        if turn == BOUNDARY:
            require(digest(body) == history[turn]["frame"] and
                    digest(packet(body, task).decode()) == history[turn]["prompt"], "different Flash starting point")
        return body, None

    def execute(**source):
        return run(binary, work, stores, task, reference["arm"], SEEDS[0], use_default=True,
                   repeat_batch=mode == "text", intervention=inspect, **source)

    row = execute(reader=reader) if reader else execute(plan=["SCRIPT"] * (BOUNDARY + 1))
    require(len(row["steps"]) > BOUNDARY and row == execute(replay=row), "continuation did not replay")
    for step in row["steps"][:BOUNDARY]:
        del step["native_event"]
    require(row["steps"][:BOUNDARY] == history[:BOUNDARY], "different actions or observations")
    independent_score(task, row)
    if not reader:
        require(row["answer"] == "SCRIPT", "scripted reply did not reach the CLI")
    return dict(condition=mode, reference=digest(reference), revision=os.environ["GITHUB_SHA"],
                model=reader[1] if reader else "script", **row)


def compare(binary, history, out, block=None, reader=None):
    count = 0
    for number, group in groups(history):
        if block and number != block:
            continue
        name = group[0]["case"]
        task = case(int(name[:2]), name[-1])

        def collect(work, stores):
            prompts = set()
            for ref in group:
                result = generate(binary, task, work, stores, ref, reader)
                step = result["steps"][BOUNDARY]
                prompts.add(step["prompt" if reader else "frame"])
                if out:
                    print(compact(result), file=out, flush=True)
            require(len(prompts) == len(MODES), "missing presentation contrast")

        with_examples(binary, task, collect)
        count += 1
        print(name, group[0]["arm"], count, flush=True)
    require(count == (24 // BLOCKS if block else 24), "partial block")


def summarize(root, revision):
    expected = {}
    for block, group in groups(root / "shared-flash" / "forks.jsonl"):
        for ref in group:
            yield synthetic(ref["condition"], "Flash", ref)
            for size in SIZES:
                expected[size, block, digest(ref)] = ref
    for size in SIZES:
        for block in range(1, BLOCKS+1):
            path = root / f"shared-{size}-{block}" / "rows.jsonl"
            for row in lines(path.read_bytes()):
                ref = expected.pop((size, block, row["reference"]))
                require(row["model"] == f"Qwen3-{size}-Q4_K_M" and row["revision"] == revision
                        and row["seed"] == SEEDS[0] and BOUNDARY < len(row["steps"]) <= 8
                        and all(row[k] == ref[k] for k in ("condition", "case", "arm"))
                        and row["steps"][:BOUNDARY] == ref["steps"][:BOUNDARY]
                        and row["steps"][BOUNDARY]["frame"] == ref["steps"][BOUNDARY]["frame"],
                        "changed boundary or wrong continuation")
                yield synthetic(row["condition"], size, row)
    require(not expected, "missing matched outcome")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--prepare", type=Path)
    action.add_argument("--reader", nargs=4, metavar=("MODEL", "SIZE", "BLOCK", "OUT"))
    action.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted" and
            not os.environ.get("BENCH_MODEL_API_KEY"), "hosted and credential free")
    if args.summary:
        data = list(summarize(args.folder, os.environ["GITHUB_SHA"]))
        write_csv(args.folder / "matched.csv", data)
        for model in (*SIZES, "Flash"):
            for mode in MODES:
                items = [r for r in data if r["model"] == model and r["panel"] == mode]
                print(model, mode, sum(r["passed"] for r in items), "/", len(items))
    else:
        workspace = Path(os.environ["GITHUB_WORKSPACE"])
        if args.prepare:
            freeze(args.prepare, args.folder)
            compare(workspace / "probe", args.folder, None)
        else:
            path, size, idx, target = args.reader
            model = load_reader(Path(path))
            require(size in SIZES and model[1] == f"Qwen3-{size}-Q4_K_M", "wrong model")
            with Path(target).open("x") as stream:
                compare(workspace / "probe", args.folder, stream, int(idx), model)
