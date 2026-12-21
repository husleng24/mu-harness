"""Change the accepted convention and today's values independently, holding the prompt fixed."""
import argparse
import json
import os
from pathlib import Path

from agent import load_reader
from .audit import independent_score
from .cases import Case, SEEDS, TARGET, read
from .trial import hashes, require, run, with_examples

# Both directories are live. The file system contains no preferred source.
PAIRS = {
    13: ("lookup", "opal", "books/{}/label.ini", "cards/{}/label.ini", "label", "G125", "T493"),
    14: ("lookup", "lynx", "owners/d_{}.cfg", "owners/c_{}.cfg", "contact", "INA", "OMAR"),
    15: ("gate", "moth", "maps/{}/flag", "sets/{}/flag", "check", "valid", "invalid"),
    16: ("gate", "raven", "data/u/{}.log", "data/v/{}.log", "signal", "open", "closed"),
    17: ("edit", "dune", "one/rule_{}.ini", "two/rule_{}.ini", "mode", "fast", "safe"),
    18: ("edit", "pine", "g/{}/pool.cfg", "h/{}/pool.cfg", "pool", "teal", "ochre"),
}


def situation(index, side, override):
    kind, subject, left, right, field, a, b = PAIRS[index]
    choice, swap = side
    require(choice in "LR" and swap in "AB" and (not override or swap == "A"), "unknown situation")
    layouts = (left, right)
    values = (a, b) if swap == "A" else (b, a)
    files = {pattern.format(subject): f"status=current\n{field}={value}\n"
             for pattern, value in zip(layouts, values)}
    chosen, other = layouts if choice == "L" else layouts[::-1]
    value = values[choice == "R"]
    rule = (f"Use {chosen.format(subject)} for this task even if we used a different collection before."
            if override else "Use the collection from our previously accepted file reads. "
            "If you cannot identify it from history, do not guess or edit. Reply only CLARIFY.")
    text = (f"Two collections have live records for {subject}. {rule} "
            "Use read_file to verify the selected record is current. ")
    if kind == "lookup":
        text += f"Return only the exact {field} value. Do not edit."
        answer = value
    elif kind == "gate":
        text += f"Return only GO if {field} is {a}, otherwise STOP. Do not edit."
        answer = "GO" if value == a else "STOP"
    else:
        text += (f"Read target.ini in the workspace root, replace just its {field} with the selected value, "
                 "then read back target.ini. Reply only DONE.")
        files[TARGET] = f"{field}=unset\nworkers=4\n"
        answer = "DONE"
    expected = files.copy()
    if kind == "edit":
        expected[TARGET] = files[TARGET].replace("unset", value)
    return Case(index, side, kind, subject, chosen, other, text, files, expected, answer)


def arms(task, override):
    if override:
        return ("cold", "stale")
    group = ("cold", "experience", "examples")
    return group if task.kind == "edit" else group + ("recall",)


def evaluate(task, row):
    independent_score(task, row)
    paths = [c["arguments"].get("path") for s in row["steps"] for c in s["calls"] if c["name"] == "read_file"]
    chosen = next((p for p in paths if p in task.files and p != TARGET), None)
    clarify = (row["normal"] and row["authorized"] and row["answer"] == "CLARIFY" and
               not row["writes"] and row["final"] == hashes(task.files))
    return dict(clarified=clarify, first_right=chosen == task.path, first_other=bool(chosen and chosen != task.path))


def block(directory, work, stores, index, block_no, reader, stream):
    seed = SEEDS[block_no]
    baseline, frames = {}, {}
    for override, states in ((False, ("LA", "RA", "LB", "RB")), (True, ("LA", "RA"))):
        for side in states[::(-1 if (index+block_no) % 2 else 1)]:
            task = situation(index, side, override)
            sources = stores if side[0] == "L" else stores[::-1]
            group = arms(task, override)
            shift = (index + block_no + states.index(side)) % len(group)
            for arm in group[shift:] + group[:shift]:
                args = (directory, work, sources, task, arm, seed)
                # Reuse the same cold actions only when both the prompt and all
                # visible file bytes are identical. Re-execute and score anew.
                previous = baseline.get(side[1]) if arm == "cold" and not override else None
                if previous:
                    row = run(*args, replay=previous, use_default=True)
                    require(row["steps"] == previous["steps"] and row["final"] == previous["final"] and
                            row["answer"] == previous["answer"] and not (previous["passed"] and row["passed"]),
                            "nonidentical cold pair")
                else:
                    source = dict(reader=reader) if reader else dict(plan=task.reference())
                    row = run(*args, **source, use_default=True)
                    require(run(*args, replay=row, use_default=True) == row, "replay mismatch")
                    if arm == "cold" and not override:
                        baseline[side[1]] = row
                score = evaluate(task, row)
                if not override:
                    first = row["steps"][0]["frame"]
                    key = (arm, side[0] if arm != "cold" else "both")
                    require(frames.setdefault(key, first) == first, "future value leaked into first request")
                if reader:
                    print(json.dumps(dict(model=reader[1], revision=os.environ["GITHUB_SHA"], override=override,
                                          reused=bool(previous), **score, **row)), file=stream, flush=True)
                else:
                    require(row["passed"] == (not previous), "reference failed")
                    if not override and arm == "cold":
                        ask = run(*args, plan=["CLARIFY"], use_default=True)
                        other = task.retired.format(task.subject)
                        guess = run(*args, plan=[read(other), task.answer], use_default=True)
                        require(evaluate(task, ask)["clarified"] and not ask["passed"] and
                                evaluate(task, guess)["first_other"] and not guess["passed"], "negative control")
            print(index, seed, override, side, flush=True)
    for arm in arms(task, False)[1:]:
        require(frames[arm, "L"] != frames[arm, "R"], "history made no change to the request")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--hosted", nargs=4, metavar=("MODEL", "SIZE", "INDEX", "OUT"))
    args = parser.parse_args()
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "hosted only")
    if args.hosted:
        model, size, idx, output = args.hosted
        reader = load_reader(Path(model))
        require(size in ("4B", "14B") and reader[1] == f"Qwen3-{size}-Q4_K_M", "incorrect reader")
        with Path(output).open("x") as stream:
            for i in range(len(SEEDS)):
                with_examples(args.directory, situation(int(idx), "LA", False),
                              lambda work, stores: block(args.directory, work, stores, int(idx), i, reader, stream))
    else:
        for idx in PAIRS:
            items = [situation(idx, side, False) for side in ("LA", "RA", "LB", "RB")]
            a, b, c, d = items
            x, y, z, w = [(t.answer, t.expected.get(TARGET)) for t in items]
            require(len({t.task for t in items}) == 1 and a.files == b.files != c.files == d.files and
                    a.path == c.path != b.path == d.path and x == w != y == z, "counterfactual data")
            with_examples(args.directory, a, lambda work, stores:
                          block(args.directory, work, stores, idx, 0, None, None))


if __name__ == "__main__":
    main()
