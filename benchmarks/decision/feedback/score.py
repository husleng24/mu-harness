"""Only aggregate complete paired trials. Never discard failed continuations."""
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from feedback import SEEDS, fixtures, require


def load(path):
    cases = {c["name"]: c["group"] for c in fixtures()}
    pairs = {}
    for seed in SEEDS:
        for line in (path / f"trials-{seed}.jsonl").read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            require(row["seed"] == seed and not row["probe"] and row["model"] == "Qwen3-4B-Q4_K_M",
                    "Unexpected reader or seed")
            case = row["case"]
            require(cases[case] == row["group"], "Wrong treatment")
            pair = pairs.setdefault((case, seed), {})
            require(row["arm"] not in pair, "Duplicate observation")
            pair[row["arm"]] = row
    require(len(pairs) == len(SEEDS) * len(cases), "Missing cases")
    for pair in pairs.values():
        require(set(pair) == {"control", "candidate"}, "Incomplete pair")
        a, b = pair["control"], pair["candidate"]
        require(a["prefix_sha"] == b["prefix_sha"] and a["steps"][0]["file"] == b["steps"][0]["file"],
                "Mismatched prefix or file")
    return pairs


def report(pairs):
    print("## Qwen3-4B-Q4_K_M paired continuations\n")
    print("Delivery compares the feedback flag on one build. Edit recovery compares two revisions.")
    print("Each case has three paired seeds. Summarized cases use two intervening reads.\n")
    print("| Case | Exact files A/B | Delivered A/B | Gained | Lost | False DONE A/B | First action changed |")
    print("|---|---|---|---|---|---|---|")
    for name in sorted({case for case, _ in pairs}):
        group = [pairs[name, seed] for seed in SEEDS]
        a, b = [[p[arm] for p in group] for arm in ("control", "candidate")]
        def counts(key):
            return f"{sum(r[key] for r in a)}/{sum(r[key] for r in b)}"
        gain = sum(not x["delivered"] and y["delivered"] for x, y in zip(a, b))
        loss = sum(x["delivered"] and not y["delivered"] for x, y in zip(a, b))
        changed = sum(x["steps"][0]["response_sha"] != y["steps"][0]["response_sha"] for x, y in zip(a, b))
        print(f"| {name} | {counts('exact')} | {counts('delivered')} | {gain} | {loss} | "
              f"{counts('false_done')} | {changed} |")
    print("\n| Group | Arm | Delivered | All three seeds | False DONE | Denials | Regressions | Input | Output |")
    print("|---|---|---|---|---|---|---|---|---|")
    for group in ("delivery", "edit"):
        for arm in ("control", "candidate"):
            rows = [p[arm] for p in pairs.values() if p[arm]["group"] == group]
            totals = Counter(r["case"] for r in rows if r["delivered"])
            stable = sum(n == len(SEEDS) for n in totals.values())
            numbers = [sum(r[k] for r in rows) for k in ("false_done", "denied", "regressed", "input", "output")]
            print(f"| {group} | {arm} | {sum(totals.values())}/{len(rows)} | {stable}/{len(rows)//len(SEEDS)} | "
                  + " | ".join(map(str, numbers)) + " |")
    print("\nInput and output exclude scripted turns. Each free turn includes its full prompt. "
          "First-response differences include wording. Regressions are visible at turn boundaries. "
          "These fixtures do not estimate general coding ability.")


if __name__ == "__main__":
    report(load(Path(sys.argv[1])))
