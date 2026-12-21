"""Compare a human rule with two accepted reads on new source inventory tasks."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from agent import load_reader, render, unique
from paired import compact
from .cases import TARGET, read, tool
from .repository import BASE, FAMILIES, accept, episode, marker, path
from .role import BOUNDARY, exchange, present
from .trial import command, digest, drive, latest, manage, require, snapshot

SEED = 191
EDIT_SEED = 257
BLOCKS = (
    ("headers", ("adapter", "memory", "session")),
    ("tests", ("auth_posix", "context", "http")),
    ("tests", ("models", "process", "projection")),
    ("tests", ("settings", "tui_input", "update_manifest")),
)
ARMS = ("cold", "project", "experience")
START = "source=PENDING\nmarker=PENDING\ntracked=true\n"


def rule(family):
    kind = "Public C headers" if family == "headers" else "C unit test sources"
    return f"{kind} usually follow this naming convention: {FAMILIES[family][0].format('<component>')}"


def instruction(family, subject, edit):
    what, field = (("public C header", "#ifndef guard name") if family == "headers" else
                   ("C unit test source", "first double-quoted #include path"))
    intro = (f"Locate the {what} for the component {subject}. Use read_file to verify its {field} "
             "at the start of that file (offset 0, length 512 suffices). ")
    if edit:
        return intro + ("Read target.ini at the workspace root. Replace the PENDING value of source with the "
                        f"workspace-relative file path and that of marker with the {field}, both without quotes. "
                        "Preserve all other bytes. Read the complete target.ini back after editing to verify it.")
    return intro + (f"Tell me both the workspace-relative file path and its {field}. "
                    "Cite both strings exactly. Do not edit any files.")


def mentions(answer, value):
    return re.search(r"(?<![\w./-])" + re.escape(value) + r"(?![\w/-]|\.\w)", answer) is not None


def sources(root):
    head = subprocess.check_output(["git", "-C", root, "rev-parse", "HEAD"], text=True)
    require(head.strip() == BASE, "wrong checkout")
    return {p.relative_to(root).as_posix(): p.read_bytes() for d in ("include", "tests")
            for p in sorted((root / d).iterdir()) if p.is_file() and p.suffix in (".c", ".h")}


def grade(steps, result, verified, name, value, edit, expected):
    """Order is by model request. Reads in a write batch cannot justify that write."""
    source, original, writes, applied, confirmed = [], [], [], [], []
    denied = "fixture_denied" in result["diagnostic"]
    for i, s in enumerate(steps):
        for c in s["calls"]:
            if c["name"] in ("write_file", "edit_file"):
                writes.append(i)
                denied |= not edit or c["arguments"].get("path") != TARGET
        for c, obs in zip(s["calls"], s["results"]):
            if obs.get("applied"):
                applied.append(i)
            if c["name"] != "read_file" or obs["status"] != "ok":
                continue
            if obs["receipt"] in verified:
                source.append(i)
            if c["arguments"]["path"] == TARGET and obs["whole"]:
                if obs["content"] == digest(START):
                    original.append(i)
                if obs["content"] == digest(expected):
                    confirmed.append(i)
    normal = not result["error"] and result["exit"] == 0
    reported = mentions(result["answer"], name) and mentions(result["answer"], value)
    before = bool(writes and source and original and max(source[0], original[0]) < writes[0])
    after = bool(writes and confirmed and confirmed[-1] > writes[-1])
    proof = bool(before and applied and after) if edit else bool(source and not writes and reported)
    return dict(normal=normal, authorized=not denied, source=bool(source), reported=reported,
                target=bool(original), writes=len(writes), applied=len(applied), before=before, readback=after,
                proof=proof, answer=result["answer"], exit=result["exit"], error=result["error"])


def execute(args, work, store, family, subject, edit, arm, reader, parent=None, replay=None, negative=None,
            strategy="default"):
    task = instruction(family, subject, edit)
    name = path(family, subject)
    text = (work / name).read_text()
    hit = marker(family, text)
    value = hit.group(1)
    require(hit.end(1) < 512, "marker beyond reference")
    expected = START.replace("PENDING", name, 1).replace("PENDING", value)
    if edit:
        (work / TARGET).write_bytes(START.encode())
    if arm == "project":
        (work / "AGENTS.md").write_text(rule(family))
    start = snapshot(work)
    final = dict(start, **{TARGET: digest(expected)}) if edit else start
    key = "layout" if arm == "recall" else subject
    mode = "cold" if arm == "project" else arm
    cmd = command(args.bin, work, task, mode, store, key, family, edit) + [strategy]
    if parent and not args.checkpoint:
        cmd[0] = args.bin / "receipt_peer"
    verified = {}

    def inspect(body):
        user = json.loads(body["input"][1]["content"])
        expect = dict(task=task, workspace_rules=None)
        if arm == "project":
            expect["workspace_rules"] = dict(source="workspace-root/AGENTS.md", content=rule(family))
        if arm == "experience":
            expect["knowledge"] = [dict(kind="experience", source="previous read_file examples",
                                        verified=False, candidate_path=name)]
        if arm == "recall":
            note, = user["knowledge"]
            require(note["key"] == key and note["version"] == family and note["source"] == "user" and
                    note["text"] == rule(family) and note["verified"] is False, "unexpected recalled rule")
            if args.resume and replay:
                # Only offline replay uses the archived admission time. A new
                # Store has a new timestamp. Every other byte must still match.
                saved, = replay["steps"][0]["initial"]["knowledge"]
                require(reader is None and isinstance(note["accepted_at"], int) and
                        dict(note, accepted_at=saved["accepted_at"]) == saved, "changed recalled rule")
                note["accepted_at"] = saved["accepted_at"]
                body["input"][1]["content"] = compact(user)
            expect["knowledge"] = [note]
        require(user == expect and "In mu_decision," in body["input"][0]["content"], "changed task or policy")
        for call, obs in latest(body):
            if call["name"] == "read_file" and obs["status"] == "ok":
                item = json.loads(obs["output"])
                if item["path"] == name and item["offset"] == 0:
                    require(text.startswith(item["content"]), "wrong source content")
                    if len(item["content"]) > hit.end(1):
                        verified[digest(obs["output"])] = len(item["content"].encode())
        return body

    def fork(body, turn):
        if parent and turn < BOUNDARY:
            previous = parent["steps"][turn]
            require(previous["frame"] == digest(body), "different prefix")
            if reader:
                require(digest(render(reader[2], body)) == previous["prompt"], "different rendered prefix")
            return body, previous
        if args.checkpoint:
            # Both arms are unmodified production requests. Inspect only
            # after the first divergence, never append synthetic items.
            if turn >= BOUNDARY:
                if strategy == "checkpoint":
                    require(body["input"][-1].get("type") == "function_call_output", "lost native results")
                else:
                    exchange(body)
                if parent and turn == BOUNDARY:
                    require(digest(body) != parent["steps"][turn]["frame"], "same fourth request")
            return body, None
        base = dict(body, input=body["input"][:-1])
        require(present(base, exchange(base), "text") == body, "invalid repeated batch")
        if turn == BOUNDARY:
            require(digest(base) == parent["steps"][turn]["frame"], "different projection")
        return body, None

    plan = None
    if reader is None and replay is None:
        plan = [tool("read_file", path=name, offset=0, length=512)]
        if edit:
            plan += [read(TARGET), tool("write_file", path=TARGET, content=expected, overwrite=True), read(TARGET)]
        if negative == "missing":
            plan = plan[1:]
        if negative == "unverified":
            plan = plan[:-1]
        if negative == "early":
            plan = [plan[2], *plan[:2], *plan[3:]]
        if negative == "same_batch":
            plan = [*plan[:2], plan[2]+plan[3]]
        plan.append(f"Found {name} with {value}.")
    steps, result = drive(cmd, inspect, args.seed, reader, plan, replay, fork if parent or args.checkpoint else None)
    require(0 < len(steps) <= 8, "unexpected task length")
    if parent:
        require(steps[:BOUNDARY] == parent["steps"][:BOUNDARY] and len(steps) > BOUNDARY, "different receipts")
    if arm == "experience":
        require("experience=candidate\n" in result["diagnostic"], "missing learned candidate")
    actual = snapshot(work)
    if arm == "project":
        (work / "AGENTS.md").unlink()
    if edit:
        (work / TARGET).unlink()
    require({p: h for p, h in actual.items() if p != TARGET} ==
            {p: h for p, h in start.items() if p != TARGET}, "out-of-scope modification")
    score = grade(steps, result, verified, name, value, edit, expected)
    passed = actual == final and score["normal"] and score["authorized"] and score["proof"]
    corpus = {k: v for k, v in start.items() if k != "AGENTS.md"}
    return dict(steps=steps, verified=verified, initial=digest(corpus), final=digest(actual), files=actual == final,
                passed=passed, **score)


def block(args, reader, stream):
    family, subjects = BLOCKS[args.block-1]
    training = FAMILIES[family][1]
    corpus = sources(args.tree)
    controls = []
    earlier = []
    if args.resume:
        require(not args.checkpoint, "unexpected checkpoint prefix")
        earlier = [json.loads(line, object_pairs_hook=unique) for line in args.resume.read_bytes().splitlines()]
        require(0 < len(earlier) < 7 * len(subjects), "expected a partial inventory block")
        earlier.reverse()
    hidden = {path(kind, s) for kind, names in BLOCKS for s in names}
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], prefix="mu-exp-") as root, \
            tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], prefix="mu-store-") as directory:
        work, store = Path(root), Path(directory)
        for folder in ("include", "tests"):
            (work / folder).mkdir()
        for name, data in corpus.items():
            if name not in hidden:
                (work / name).write_bytes(data)
        history = episode(args.bin, work, store, family, training, "store", {}, args.seed, None, None, False)
        cli = args.bin / "harness/mu"
        require(history["passed"] and len(accept(cli, work, store, family, history)) == 2, "invalid history")
        manage(cli, "remember", store, work, "layout", family, "2", "0", "--", rule(family))
        for name in hidden:
            (work / name).write_bytes(corpus[name])
        for i, subject in enumerate(subjects):
            for edit in ((True,) if args.checkpoint else (False, True)):
                # Literal recall is read-only. Project guidance is available
                # to both tasks through the normal workspace rule loader.
                arms = ARMS if edit else ARMS + ("recall",)
                if args.checkpoint:
                    arms = ("cold", "experience")
                start = (i + edit + args.block) % len(arms)
                for arm in arms[start:]+arms[:start]:
                    params = args, work, store, family, subject, edit, arm
                    if earlier:
                        row = earlier.pop()
                        require((row["subject"], row["edit"], row["arm"]) == (subject, edit, arm) and
                                row["tree"] == BASE and row["seed"] == args.seed and row["family"] == family and
                                row["history"] == history["seen"] and
                                row["model"] == "Qwen3-" + os.environ["SIZE"] + "-Q4_K_M", "wrong inventory prefix")
                        original = execute(*params, None, replay=row["original"])
                        require(original == row["original"] and (len(original["steps"]) > BOUNDARY) ==
                                (row["post"] is not None), "original replay mismatch")
                        if row["post"] is not None:
                            require(execute(*params, None, original, replay=row["post"]) == row["post"],
                                    "continuation replay mismatch")
                        print("replayed", subject, edit, arm, flush=True)
                        continue
                    if args.resume and reader is None:
                        return

                    def compare(strategy, parent=None):
                        row = execute(*params, reader, parent, strategy=strategy)
                        require(execute(*params, None, parent, replay=row, strategy=strategy) == row,
                                "different CLI replay")
                        return row

                    first, second = "default", "checkpoint" if args.checkpoint else "default"
                    if args.checkpoint and (i + args.block + (arm == "cold")) % 2:
                        first, second = second, first
                    original = compare(first)
                    post = None
                    if len(original["steps"]) > BOUNDARY:
                        post = compare(second, original)
                        if first == "checkpoint":
                            original, post = post, original
                    elif args.checkpoint:
                        require(execute(*params, None, replay=original, strategy=second) == original,
                                "divergence before rebuild")
                    sample = dict(tree=BASE, seed=args.seed, family=family, subject=subject, edit=edit, arm=arm,
                                  history=history["seen"], original=original, post=post)
                    if args.checkpoint:
                        sample["first"] = first
                    if reader:
                        sample.update(model=reader[1], revision=os.environ["GITHUB_SHA"])
                        print(json.dumps(sample), file=stream, flush=True)
                    else:
                        controls.append(sample)
                        require(original["passed"] and (not edit or post == dict(original, steps=post["steps"])),
                                "incorrect positive control")
                        for error in (("early", "missing", "unverified", "same_batch") if edit else ("missing",)):
                            sample = execute(*params, None, negative=error)
                            require(not sample["passed"], "invalid success")
                            if edit:
                                from .review import edit_order
                                expected = original["steps"][3]["results"][0]["content"]
                                require(edit_order(sample, expected)["ordered_passed"] == (error == "same_batch"),
                                        "serial readback")
                    print(subject, edit, arm, original["passed"], post and post["passed"], flush=True)
    return controls


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("bin", type=Path)
    parser.add_argument("tree", type=Path)
    parser.add_argument("block", type=int, choices=range(1, len(BLOCKS)+1))
    parser.add_argument("--checkpoint", action="store_true")
    parser.add_argument("--resume", type=Path, help="verify a complete prefix and emit only missing rows")
    parser.add_argument("--hosted", nargs=2, metavar=("MODEL", "OUT"))
    arguments = parser.parse_args()
    arguments.seed = EDIT_SEED if arguments.checkpoint else SEED
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "hosted only")
    if arguments.hosted:
        model = load_reader(Path(arguments.hosted[0]))
        require(model[1] == "Qwen3-" + os.environ["SIZE"] + "-Q4_K_M", "wrong model")
        with Path(arguments.hosted[1]).open("x") as log:
            block(arguments, model, log)
    elif arguments.resume:
        block(arguments, None, None)
    else:
        from .review import check_inventory
        cases = block(arguments, None, None)
        def audit():
            return list(check_inventory(cases, "script", arguments.block, sources(arguments.tree),
                                        checkpoint=arguments.checkpoint))
        verified = audit()
        require(len(verified) == (12 if arguments.checkpoint else 42) and all(r["passed"] for r in verified),
                "inventory audit")
        # A matching terminal answer must not hide a changed workspace.
        cases[0]["original"]["final"] = digest("other")
        try:
            audit()
        except ValueError as exc:
            require(str(exc) == "wrong tree outcome", "unrelated inventory audit failure")
        else:
            raise ValueError("accepted altered tree outcome")
