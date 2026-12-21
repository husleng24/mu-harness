"""Hosted controls for eligibility, frame parity and causal scoring."""
import json
from pathlib import Path
import sys

from .audit import independent_score
from .cases import DESIGNS, EXAMPLES, TARGET, VERSION, case, read, tool
from .trial import NewRequest, manage, require, run, with_examples


def controls(bin_dir, task, out):
    def execute(work, stores):
        def check(arm, plan, name, passed):
            row = run(bin_dir, work, stores, task, arm, 0, plan=plan)
            require(row["passed"] == passed, (task.key, arm, name, row))
            independent_score(task, row)
            print(json.dumps(dict(test=name, **row)), file=out)
            return row

        group = [check(a, task.reference(), "reference", True) for a in task.arms]
        for row in group:
            require(run(bin_dir, work, stores, task, row["arm"], 0, replay=row) == row,
                    "CLI replay differs from reference")
            default = run(bin_dir, work, stores, task, row["arm"], 0, plan=task.reference(),
                          use_default=True, prefix=row)
            independent_score(task, default)
            n = default["reused"]
            require(default["passed"] and n == min(3, len(row["steps"])) and
                    row["steps"][:n] == default["steps"][:n],
                    f"unexpected default context boundary {task.key} {row['arm']} {n}")
        try:
            same = run(bin_dir, work, stores, task, "cold", 0, use_default=True, prefix=group[0])
        except NewRequest as changed:
            require(task.changed and changed.args == (3,), "stopped at wrong request")
        else:
            require(not task.changed and same.pop("reused") == len(same["steps"]) and same == group[0],
                    "a fully shared trace changed")
        require(len({r["steps"][0]["tools"] for r in group}) == 1, "changed tools")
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


if __name__ == "__main__":
    with Path(sys.argv[2]).open("x") as stream:
        for i in range(1, len(DESIGNS) + 1):
            for side in "AB":
                controls(Path(sys.argv[1]), case(i, side), stream)
