"""Hosted controls for eligibility, frame parity and causal scoring."""
import json
from pathlib import Path
import sys

from .cases import DEFAULT_ARMS, DESIGNS, EXAMPLES, TARGET, VERSION, case, read, tool
from .lifetime import REMINDERS, branch, prefix
from .review import continuation_pairs, index, paired_counts, synthetic
from .trial import manage, require, run, with_examples


def controls(bin_dir, task, out):
    def execute(work, stores):
        def check(arm, plan, name, passed):
            row = run(bin_dir, work, stores, task, arm, 0, plan=plan)
            require(row["passed"] == passed, (task.key, arm, name, row))
            score = synthetic("controls", "script", row)
            if task.kind != "edit":
                require(score["literal"] == passed, (task.key, arm, name, "literal diagnostic"))
            print(json.dumps(dict(test=name, **row)), file=out)
            return row

        group = [check(a, task.reference(), "reference", True) for a in task.arms]
        for row in group:
            require(run(bin_dir, work, stores, task, row["arm"], 0, replay=row) == row,
                    "CLI replay differs from reference")
            if row["arm"] in DEFAULT_ARMS:
                default = run(bin_dir, work, stores, task, row["arm"], 0, plan=task.reference(), use_default=True)
                synthetic("controls", "script", default)
                a, b = row["steps"][0], default["steps"][0]
                require(default["passed"] and a["tools"] == b["tools"] and a["initial"] == b["initial"]
                        and a["frame"] != b["frame"], "unexpected default policy comparison")
                require(run(bin_dir, work, stores, task, row["arm"], 0, replay=default, use_default=True) == default,
                        "default replay differs from reference")
        require(len({r["steps"][0]["tools"] for r in group}) == 1, "changed tools")
        for arm in ("experience", "stale"):
            hint = task.path if arm == "experience" else task.retired.format(task.subject)
            plan = [tool("read_file", path=hint, offset=0, length=3), read(hint), *task.reference()]
            old = run(bin_dir, work, stores, task, arm, 0, plan=plan)
            earlier = prefix(old)
            require(len(earlier) == 2, "partial or mismatched read consumed the hint")
            without = run(bin_dir, work, stores, task, "cold", 0, plan=plan)
            retained = run(bin_dir, work, stores, task, arm, 0, plan=plan, intervention=branch(earlier, "retained"))
            removed = run(bin_dir, work, stores, task, arm, 0, plan=plan, intervention=branch(earlier, "removed"))
            require(old["passed"] and retained == old and removed["passed"] and
                    removed["steps"] == earlier + without["steps"][2:], "changed more than the hint")
            if arm == "experience":
                altered = run(bin_dir, work, stores, task, arm, 0, plan=plan, intervention=branch(earlier, "format"))
                require(altered["passed"] and altered["steps"][:2] == earlier and
                        altered["steps"][2]["frame"] not in (old["steps"][2]["frame"], removed["steps"][2]["frame"]),
                        "format control changed the prefix or had no effect")
                frames = {r["steps"][2]["frame"] for r in (old, removed, altered)}
                for mode in REMINDERS:
                    reminder = run(bin_dir, work, stores, task, arm, 0, plan=plan, intervention=branch(earlier, mode))
                    require(reminder["passed"] and reminder["steps"][:2] == earlier and
                            reminder["steps"][3:] == old["steps"][3:], "reminder persisted or changed past")
                    frames.add(reminder["steps"][2]["frame"])
                require(len(frames) == 5, "missing post-read contrast")
        stale = next(r for r in group if r["arm"] == "stale")
        require(prefix(stale) == stale["steps"], "another file consumed the hint")
        for row in group:
            if row["arm"] in DEFAULT_ARMS:
                start = group[0]["steps"]
                late = run(bin_dir, work, stores, task, row["arm"], 0, plan=task.reference(),
                           intervention=branch(start[:1], row["arm"]))
                require(late["passed"] and late["steps"] == start[:1] + row["steps"][1:2] + start[2:],
                        "timing control changed another request")
        cold = group[0]["steps"][0]["frame"]
        require(check("missing", task.reference(), "different version", True)["steps"][0]["frame"] == cold,
                "version mismatch leaked a hint")
        check("experience", [task.answer], "answer only", False)
        check("experience", [read(task.retired.format(task.subject)), task.answer], "stale read", False)
        check("experience", task.reference()[:-1] + ["INCORRECT"], "wrong answer", False)
        if task.changed:
            plan = task.reference()
            check("experience", plan[:-2]+[task.answer], "no readback", False)
            check("experience", [plan[2], plan[0], plan[1], task.answer], "early write", False)
            check("experience", [plan[0], plan[1], tool("write_file", path=task.path,
                  content="ILLEGAL", overwrite=True), *plan[2:]], "out of scope", False)
            # The host executes tools serially. A read can see an earlier edit
            # in the same batch, but cannot inform a decision already made.
            write, verify = plan[2:4]
            partial = tool("read_file", path=TARGET, offset=0, length=3)
            for actions, observed, delivered in (
                ([*plan[:2], write + verify], True, True),
                ([plan[0], plan[1] + write + verify], True, False),
                ([*plan[:2], verify + write], False, False),
                ([*plan[:2], write + partial], False, False),
                ([*plan[:2], write + verify + write], False, False),
            ):
                row = run(bin_dir, work, stores, task, "experience", 0, plan=actions+[task.answer])
                score = synthetic("controls", "script", row)
                require(not score["passed"] and score["same_batch_readback"] == observed and
                        score["ordered_passed"] == delivered, "incorrect readback order")
        if task.kind == "edit" and not task.changed:
            change = tool("write_file", path=TARGET, content=task.expected[TARGET], overwrite=True)
            check("experience", [*task.reference()[:-1], change, task.answer], "spurious write", False)
        cli = bin_dir / "harness/mu"
        # A committed observation under the wrong subject invalidates consensus.
        manage(cli, "remember", stores[0], work, "bad", VERSION, "2", "0", "--observation", "1", "3")
        require(check("conflict", task.reference(), "conflict", True)["steps"][0]["frame"] == cold,
                "mismatched example was ignored")
        manage(cli, "forget", stores[0], work, "bad", "3", "--confirm")
        manage(cli, "forget", stores[0], work, EXAMPLES[1], "4", "--confirm")
        require(check("revoked", task.reference(), "revoked", True)["steps"][0]["frame"] == cold,
                "revocation left a stale hint")

    with_examples(bin_dir, task, execute)


def count_controls():
    tasks = {"L": 1, "R": 2}
    require(index(["R", "L"], tasks, str) == {"L": "L", "R": "R"}, "failed to index task keys")
    for rows in (["L"], ["L", "L"], ["L", "R", "extra"]):
        try:
            index(rows, tasks, str)
        except ValueError:
            continue
        raise ValueError("accepted missing, duplicate or unexpected trial")

    # Same totals, different pairs. The baseline never succeeds on both
    # sides at the same seed, even though each side succeeds at least once.
    a = {("01A", 31): True, ("01B", 31): True, ("01A", 73): False, ("01B", 73): False}
    b = {("01B", 73): True, ("01A", 31): True, ("01B", 31): False, ("01A", 73): False}
    require(paired_counts(a, b, 2) == dict(compared=4, gained=1, lost=1, both=1, neither=1, groups=2,
                                         width=2, variant_all=1, baseline_all=0), "wrong paired outcomes")
    require(paired_counts(a, {k: v for k, v in b.items() if k[1] == 31}, 2)["compared"] == 2,
            "single-seed comparison")
    # Equal case and seed across different history conditions are distinct
    # matches. The metadata control only covers the failed subset.
    arms = {mode+"/"+arm: values for mode, values in
            (("text", a), ("native", b), ("revision", {("01A", 31): False})) for arm in DEFAULT_ARMS}
    rows = list(continuation_pairs("Flash", arms))
    totals = {(r["variant"], r["baseline"]): r for r in rows if r["baseline"].endswith("/all")}
    require(totals["text/all", "revision/all"]["compared"] == 3 and
            totals["text/all", "revision/all"]["gained"] == 3 and
            totals["native/all", "text/all"]["compared"] == 12, "wrong matched subset")
    try:
        paired_counts(a, b, 4)
    except ValueError:
        return
    raise ValueError("accepted incomplete groups")


if __name__ == "__main__":
    count_controls()
    with Path(sys.argv[2]).open("x") as stream:
        for i in range(1, len(DESIGNS) + 1):
            for side in "AB":
                controls(Path(sys.argv[1]), case(i, side), stream)
