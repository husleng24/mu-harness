"""Reconcile sanitized PTY observations from both frontends and both platforms."""
import argparse
import hashlib
import json
from pathlib import Path
import re


# Requests, approved or offered actions, terminal result.
CASES = {"none": (1, 0, "none"), "budget": (1, 0, "request_budget"), "read": (2, 0, "none"), "repair": (4, 3, "staged"),
         "fixed": (2, 1, "none"), "mixed": (3, 1, "staged"), "refuse": (3, 1, "refused"),
         "drift": (3, 1, "drift"), "cancel": (1, 1, "cancel"), "crash": (1, 1, "crash"),
         "clean": (2, 1, "unchanged"), "build": (5, 3, "staged")}
SHARED = ("mixed", "refuse", "drift", "cancel", "clean", "build", "budget")
UIs = ("run", "tui")


def check(value, reason):
    if not value:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_case(text, ui, case, evidence):
    lines = text.splitlines()
    expected, actions, outcome = CASES[case]

    def fields(prefix):
        return [line[len(prefix)+1:] for line in lines if line.startswith(prefix + " ")]

    def one(name):
        value, = fields(name)
        return json.loads(value)

    entry = {"cancel": 130, "crash": -9, "drift": 1, "budget": 1}.get(case, 0)
    check(fields("entry") == [f"{ui} {case} {entry}"], "wrong exit")
    count, digest = fields("input")[0].split()
    check(len(fields("input")) == 1 and re.fullmatch("[a-f0-9]{64}", digest), "input")
    if case in ("build", "clean"):
        reference = evidence["inputs"]["defect" if case == "build" else "clean"]
        check(int(count) == reference["files"] and digest == reference["input_sha256"], "source mismatch")
    expected_prompts = ["start"] + ["action"] * actions
    if outcome in ("staged", "refused", "unchanged", "drift"):
        expected_prompts.append("verification")
    if outcome in ("staged", "refused", "drift"):
        expected_prompts.append("export")
    check(fields("prompt") == [case+" "+s for s in expected_prompts], "approval order")
    check([json.loads(row) for row in fields("dispatch")] ==
          [dict(request=i+1) for i in range(expected)], "unexpected dispatches")
    result = dict(requests=expected, prompts=expected_prompts, files=int(count), input_sha256=digest,
                  exit=entry, outcome=outcome)
    if outcome != "staged":
        check(not fields("published") and not fields("applied") and not fields("rebuilt"), "unexpected delivery")
    if case == "budget":
        receipt, actual = one("cleanup"), one("result")
        check(not fields("answer") and not actual["ok"] and actual["stop"] == outcome and
              actual["posts"] == 1 and actual["started"] == 0 and actual["code"] == -1
              and "MU_SESSION_BUDGET" in actual["diagnostic"] and one("stopped")["reason"] == outcome,
              "wrong stop reason")
        check(receipt["ok"] and receipt["empty"] and receipt["unmounted"] and receipt["removed"] and
              receipt["exit"] == 1 and receipt["reason"] == "exited", "budget cleanup")
        check(fields("PASS") == [f"{ui} {case}"], "missing budget assertions")
        result["cleanup"] = receipt
        return result
    if entry:
        check(not fields("result"), "unexpected completion")
        if case in ("crash", "cancel"):
            check(fields("STOP") == [f"{case} {entry}"], "stop not checked")
        else:
            check(one("stopped")["reason"] == "source or destination drift", "wrong refusal")
        return result
    receipt = one("cleanup")
    check(receipt["ok"] and receipt["removed"] and receipt["empty"] and receipt["unmounted"]
          and not receipt["errors"] and receipt["exit"] == 0 and receipt["reason"] == "exited", "cleanup")
    actual = one("result")
    # These fields describe the independent verifier, not a model tool invocation.
    verified = "verification" in expected_prompts
    check(actual["posts"] == expected == one("answer")["dispatches"] and actual["code"] == (0 if verified else -1)
          and actual["ok"] and actual["outcome"] == outcome and actual["started"] == int(verified),
          "incomplete result")
    if outcome == "staged":
        patch = actual["staged"]
        check(re.fullmatch("[a-f0-9]{64}", patch) and fields("applied") == [patch] and
              one("published") == dict(sha256=patch, durable=True, committed=False, applied=False),
              "patch mismatch")
        check(text.index("cleanup {") < text.index("published {") < text.index("applied "), "publication order")
        result["patch_sha256"] = patch
        if case == "build":
            frozen = evidence["isolated_ctest"]["input_sha256"]
            check(fields("rebuilt") == [frozen] and frozen == evidence["inputs"]["fixed"]["input_sha256"],
                  "different independent input")
            result["rebuilt_sha256"] = frozen
    check(fields("PASS") == [f"{ui} {case}"], "missing assertions")
    result["cleanup"] = receipt
    return result


def compare(raw, folder, commit, evidence):
    check(raw.startswith(f"SOURCE {commit} clean ") and raw.rstrip().endswith("GUEST_EXIT=0"),
          "Linux guest failed")
    cases, logs, identities = {}, {"linux": sha(raw.encode())}, {}
    for platform in ("linux", "darwin"):
        for ui in UIs:
            for case in CASES if platform == "linux" else SHARED:
                name = f"{platform}-{ui}-{case}"
                if platform == "linux":
                    start, end = f"Testing {ui} {case}\n", f"RETIRED {ui} {case}\n"
                    check(raw.count(start) == raw.count(end) == 1, "missing retirement")
                    section = raw.split(start, 1)[1].split(end, 1)[0]
                else:
                    section = (folder / f"macB-{ui}-{case}.log").read_text()
                    logs[name] = sha(section.encode())
                data = read_case(section, ui, case, evidence)
                contract = {k: v for k, v in data.items() if k != "cleanup"}
                check(identities.setdefault(case, contract) == contract, "cross-platform mismatch")
                cases[name] = data
    check(len({identities[c]["input_sha256"] for c in ("mixed", "refuse", "drift")}) == 1,
          "drift and refusal require identical baselines")
    return dict(commit=commit, logs=logs, cases=cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit")
    parser.add_argument("linux", type=Path)
    parser.add_argument("mac_directory", type=Path)
    parser.add_argument("independent", type=Path)
    args = parser.parse_args()
    result = compare(args.linux.read_text(), args.mac_directory, args.commit,
                     json.loads(args.independent.read_bytes()))
    print(json.dumps(result, indent=2))
