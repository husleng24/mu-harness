"""Reconcile the published continuations, scripted controls and transfer ledgers on CI."""
from itertools import product
import json
from pathlib import Path
import tempfile
import sys

sys.path.insert(0, str(Path(__file__).parent))
import compare
from feedback import SEEDS, require
from paired import compact
from transfer import observed, TASK, KEY


def lines(path):
    return [json.loads(row) for row in path.read_text().splitlines()]


def traces(folder):
    return [r for p in Path(folder).glob('trials-*.jsonl') if p.name != 'trials-fixture.jsonl' for r in lines(p)]


def check_meter(path, count):
    real = lines(Path(path, "usage-flash.jsonl"))
    attempted = [r["attempt"] for r in real if "attempt" in r]
    actual = [r for r in real if "request" in r]
    require(attempted == [r["request"] for r in actual] == list(range(1, count + 1)), "Missing or repeated attempt")
    steps = [s for r in traces(path) for s in r["steps"]]
    require(len(steps) == count, "Unmatched requests")
    for r, s in zip(actual, steps):
        require(r["model"] == "deepseek-flash" and r["status"] == 200, "Unexpected response")
        require(0 < r["output"] <= r["cap"] == 512 and 0 < r["request_bytes"] <= 65536, "Limit")
        require(r["input"] == r["miss"] + r["hit"] and r["total"] == r["input"] + r["output"], "Usage")
        require(all(r[k] == s[k] for k in ("input", "output", "hit", "miss")), "Wrong request ordering")
    return actual


def reject(rows, message):
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "trials-modified.jsonl").write_text("".join(compact(r)+"\n" for r in rows))
        try:
            compare.load(Path(tmp), True)
        except RuntimeError as err:
            require(str(err).startswith(message), "Wrong failure reason "+str(err))
        else:
            raise AssertionError("An invalid comparison passed")


def inspect():
    base = compare.load(Path("data/cross"), True)
    trials = list(base.values())
    reject(trials[:-1], "Missing")
    reject(trials + trials[:1], "Unknown or repeated")
    modified = json.loads(json.dumps(trials))
    modified[0]["steps"][0]["frame"] = "different"
    reject(modified, "Different handoff")

    # A reread can replace a historical value for the same exact range.
    payload = {"kind":"mu_context_projection","records":[{"kind":"observation","status":"ok","output":"read failed"}],
             "derived_summary":compact({"states":[{"key":KEY,"last":"x text=release=CURRENT\nregion=east\n"}]})}
    sample = {"input":[{"role":"user","content":compact({"task":TASK})},{"role":"user","content":compact(payload)}]}
    require(observed(sample)[1] is None, "Current content mistaken for original")
    for control in lines(Path("checks/transfer.jsonl")):
        for m in ("4B", "14B"):
            row=base[(f"Qwen3-{m}-Q4_K_M",control["pressure"],control["check"],control["policy"],31,control["region"])]
            require(control["steps"][0]["frame"] == row["steps"][0]["frame"], "Handoff changed on final revision")

    # Do not classify exploratory trials as additional independent baselines.
    exposure=traces("data/lookup")
    qwen=("Qwen3-4B-Q4_K_M","Qwen3-14B-Q4_K_M")
    expected = set(product(qwen, SEEDS, ("east","west"), (("decision", True), ("decision", False), ("raw",False))))
    for r in exposure:
        m, seed, region=r["model"], r["seed"], r["region"]
        expected.remove((m, seed, region, (r["policy"],r["listed"])))
        require(r["steps"][0]["original_visible"] and not r["pressure"] and r["check"]=="plain", "Lookup scope")
        if r["policy"]=="decision":
            normal=base[(m,False,"plain","decision",seed,region)]
            require(r["steps"][0]["frame"]==normal["steps"][0]["frame"], "Changing tool schema changed CLI inputs")
            same_prompt=r["steps"][0]["prompt"]==normal["steps"][0]["prompt"]
            require(same_prompt==r["listed"], "Tool schema did not have the expected effect")
    require(not expected,"Missing lookup condition")

    expected=set(product(qwen, SEEDS, ("east","west"))) | set(product(("deepseek-flash",),SEEDS[:2],("east","west")))
    fields=traces("data/fields")+traces("data/flash-fields")
    for r in fields:
        expected.remove((r["model"],r["seed"],r["region"]))
        require(r["steps"][0]["original_visible"] and r["pressure"] and r["policy"]=="decision" and
                r["check"]=="plain", "Excerpt evidence missing")
    require(not expected,"Missing field condition")
    pilot=traces("data/pilot")
    for row in trials + exposure + fields + pilot:
        require(row["snapshot"]==("PASS" if row["exact"] else "FAIL") and (row["exit"] or row["exact"]),
                "Bad final check")
        require(row["delivered"]==(row["done"] and row["exact"] and not row["exit"] and not row["error"]),
                "Wrong delivery status")
        for k in ("input","output"):
            require(sum(s.get(k,0) for s in row["steps"]) == row[k], "Token total mismatch")
    print(f"Verified {len(pilot)} pilot, {len(trials)} cross-model, {len(exposure)} lookup, {len(fields)} field continuations.")
    ledger = check_meter("data/flash",77)+check_meter("data/flash-fields",16)
    require(len(ledger)<=96, "Too many requests")
    print("Ledger reconciled", len(ledger), "requests, peak output", max(r["output"] for r in ledger),
          {k:sum(r[k] for r in ledger) for k in ("input","output","hit","miss")})
    print("Missing, duplicate and different handoff controls rejected.")


if __name__=="__main__":
    inspect()
