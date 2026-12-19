"""Independent hosted controls for paths, grading and paired input construction."""
from itertools import product
from dataclasses import replace
from pathlib import Path
import sys
from paired import compact
from .cases import DM, MODES, fixture
from .inspect_inputs import tool
from .display import digest
from .trial import require, run

IDS = tuple(f"{i:02d}" for i in range(1, 13)) + ("01r", "02r")


def modes(case):
    return DM if case.endswith("r") else MODES


def check(peer, path):
    inputs = {}
    with path.open("x") as stream:
        for case, side in product(IDS, ("A", "B")):
            for arm in modes(case):
                good = run(peer, case, side, arm, 31)
                require(good["passed"], f"Reference failure: {compact(good)}")
                print(compact(good), file=stream, flush=True)
                inputs[case, side, arm] = good["steps"][0]
            for k in ("frame", "workspace"):
                require(len({inputs[case, side, a][k] for a in DM}) == 1, "DM starting points differ")
            plain, linked = [inputs[case, side, a] for a in DM[1:]]
            require(plain["facts"] == linked["facts"] and plain["facts"] and
                    plain["presented"] != linked["presented"], "Presentation control failed")
            for bad in ("wrong", "idle"):
                row = run(peer, case, side, "decision", 31, control=bad)
                need = case in ("03", "08") or (case in ("01", "02", "01r", "02r", "04", "05", "07")
                                                  and side == "B") or (case in ("06", "09") and side == "A")
                require(row["passed"] == (bad == "idle" and not need),
                        f"Bad negative control: {case} {side} {bad}")
                print(compact(row), file=stream, flush=True)
        for case in ("01", "08"):
            require(inputs[case, "A", "decision"]["frame"] == inputs[case, "B", "decision"]["frame"],
                    "Hidden state leaked into the first handoff")
        require(inputs["01r", "A", "decision"]["frame"] != inputs["01r", "B", "decision"]["frame"],
                "First correct retrieval should distinguish the sides")
        deny = run(peer, "04", "A", "decision", 31, control="denied")
        require(deny["denied"] == 1 and not deny["passed"] and deny["files"], "Host authorization")
        print(compact(deny), file=stream, flush=True)
    unknown = run(peer, "04", "A", "decision", 31, item=replace(fixture("04", "A"), reference=[tool("DONE")]))
    first = unknown["steps"][0]
    require(first["proposals"][0]["tool"] == "other" and
            first["receipts"] == [dict(tool="other", status="error", output_sha=digest("invalid tool or arguments"))],
            "Unknown tool must stay redacted and fail at Host validation")
    print("Checked", len(inputs), "handoffs and rejection controls.")


if __name__ == "__main__":
    check(sys.argv[1], Path(sys.argv[2]))
