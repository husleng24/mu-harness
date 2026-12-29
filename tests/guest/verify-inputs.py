"""Verify the exact R36 build inputs in fresh Linux guests, one at a time."""

import argparse
import contextlib
import hashlib
import json
from pathlib import Path
import re
import stat
import sys
import tempfile

import launch


HERE = Path(__file__).resolve().parent
ACCEPTANCE = HERE.parents[1] / "docs/acceptance/r34-r41"
BASE = "0735d53e7afc9754ead90e02f3c68e640028962c"
CHECKER = "3fbb3683c0c63e62b5704d73e84e9e20bed9da1e"
PAIR = "benchmarks/decision/environment_pair.py"
# Check the authorized selection independently of the candidate log.
ROOTS = {"CMakeLists.txt", "AGENTS.md", "LICENSE", "adapters", "app", "benchmarks",
         "cmake", "environment", "examples", "host", "include", "mukernel", "tests", "third_party", "scripts"}
CASES = {"clean": "clean", "defect": "defect", "original": "fixed", "reviewed": "fixed"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encode(value):
    return json.dumps(value, separators=(",", ":")).encode()


def selected(variant):
    files = {name: entry for name, entry in launch.snapshot(BASE, variant).items()
             if name.split("/", 1)[0] in ROOTS}
    require({name.split("/", 1)[0] for name in files} == ROOTS and len(files) == 562,
            "Unexpected build input set")
    manifest = {name: [mode, len(data), launch.digest(data)] for name, (mode, data) in files.items()}
    root = encode(dict(sorted(manifest.items())))
    rows = [[name, *manifest[name][1:]] for name in sorted(manifest)]
    identity = dict(files=len(rows), bytes=sum(row[1] for row in rows),
                    input_sha256=launch.digest(encode(rows)), manifest_sha256=launch.digest(root),
                    header_sha256=manifest["tests/check.h"][2])
    return files, root, identity


# CTest generates its registration in the disposable build directory. Compare
# its complete inventory on both sides of the single assessor substitution.
ASSESS = b'''python3 -IB - "$b" <<'ASSESSOR'
import json, pathlib, subprocess, sys

build = pathlib.Path(sys.argv[1])
def inventory():
    return json.loads(subprocess.check_output(
        ['ctest', '--test-dir', build, '--show-only=json-v1']))['tests']

registered = inventory()
pair, = [item for item in registered if item['name'] == 'environment_pair']
old = '/src/benchmarks/decision/environment_pair.py'
new = '/assessor/benchmarks/decision/environment_pair.py'
if pair['command'].count(old) != 1:
    raise SystemExit('Unexpected original command')
path = build / 'CTestTestfile.cmake'
text = path.read_text()
if text.count(old) != 1:
    raise SystemExit('Ambiguous CTest registration')
path.write_text(text.replace(old, new))
pair['command'][pair['command'].index(old)] = new
if registered != inventory():
    raise SystemExit('Additional test changes')
print('ASSESSOR environment_pair', old, new)
ASSESSOR
'''


def guest_job(reviewed):
    job = (HERE / "verify.sh").read_bytes()
    marker = b'ctest --test-dir "$b" --show-only=json-v1'
    require(job.count(marker) == 1, "Unexpected guest verification script")
    # Keep the post-run snapshot check even on an unexpected CTest failure.
    return job.replace(marker, b"trap source_check ERR\n" + (ASSESS if reviewed else b"") + marker)


def pack(directory, args, case, files, manifest):
    (directory / "kernel").write_bytes(launch.checked(args.inputs / "kernel", launch.KERNEL))
    with (directory / "initrd.cpio").open("xb") as stream:
        image = launch.Initramfs(stream)
        image.system(args.inputs, args.runtime_inputs)
        for name, (mode, data) in files.items():
            image.add("src/" + name, mode, data)
        if case == "reviewed":
            # The trusted assessor imports the original modules and reads the
            # original fixtures. No source path is replaced, removed or rebound.
            image.add("assessor/" + PAIR, 0o100644, launch.git("show", CHECKER + ":" + PAIR))
            image.add("assessor/tests", stat.S_IFLNK | 0o777, b"/src/tests")
            image.add("assessor/benchmarks/live", stat.S_IFLNK | 0o777, b"/src/benchmarks/live")
            for name in files:
                if name != PAIR and name.startswith("benchmarks/decision/") and name.endswith(".py"):
                    image.add("assessor/" + name, stat.S_IFLNK | 0o777, ("/src/" + name).encode())
        image.add("manifest.json", 0o100644, manifest)
        image.add("init", 0o100755, (HERE / "init").read_bytes())
        image.add("worker.py", 0o100644, (HERE / "worker.py").read_bytes())
        image.add("job", 0o100755, guest_job(case == "reviewed"))
        image.add("suite", 0o100644, ("release\n" + CASES[case] + "\n").encode())
        image.finish()
    with (directory / "initrd.cpio").open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def capture(args):
    args.capture.mkdir(mode=0o700)
    for case, variant in CASES.items():
        print("Booting", case, file=sys.stderr, flush=True)
        files, manifest, identity = selected(variant)
        path = args.capture / (case + ".log")
        with tempfile.TemporaryDirectory() as temp, path.open("x") as out:
            directory = Path(temp)
            image = pack(directory, args, case, files, manifest)
            print("INPUT", case, identity["input_sha256"], "INITRD", image, file=out, flush=True)
            with contextlib.redirect_stdout(out):
                try:
                    launch.run(directory, 600)
                except SystemExit:
                    if case != "original":
                        raise
        # Continue past the known rejection only if its entire inventory,
        # assertion and resulting guest termination have been accounted for.
        assess_log(path, case, identity)


def inventory():
    manifest = json.loads((ACCEPTANCE / "manifest.json").read_text())
    return sorted(manifest["inventory"]["R34/A/linux"]["release"])


def assess_log(path, case, identity):
    data = path.read_bytes()
    lines = data.decode().splitlines()
    expected = 8 if case == "original" else 0
    header = f"INPUT {case} {identity['input_sha256']} INITRD "
    require(lines and lines[0].startswith(header) and re.fullmatch("[0-9a-f]{64}", lines[0][len(header):]),
            "Wrong input or missing initrd digest")
    require([line for line in lines if line.startswith("GUEST_EXIT=")] == [f"GUEST_EXIT={expected}"]
            and lines[-3:] == ["populated 0", "frozen 0", f"GUEST_EXIT={expected}"], "Guest incomplete")
    require("uid=1000(mu) gid=1000(mu) groups=1000(mu)" in lines and "NoNewPrivs:\t1" in lines
            and any(line.startswith("Linux ") and " aarch64 " in line for line in lines), "Wrong execution context")
    checked = f"SOURCE_VERIFIED {identity['files']} {identity['manifest_sha256']}"
    require([line for line in lines if line.startswith("SOURCE_VERIFIED")] == [checked, checked]
            and identity["header_sha256"] + "  tests/check.h" in lines, "Source or header drift")
    minimal = [line for line in lines if line.startswith("fixture=")]
    require(minimal == ["fixture=7 answer=8", "fixture=9 answer=10"]
            and "CLI source help=0 update=1" in lines, "Unexpected CLI or example")
    if case != "clean":
        require(lines.count(launch.USER_LINE.decode().strip()) == 1, "Missing or duplicate customization")
    results = dict(input_sha256=identity["input_sha256"], initrd_sha256=lines[0][len(header):],
                   log_sha256=launch.digest(data), guest_exit=expected)
    for binary in ("mu", "mu-minimal"):
        sha, = [line.split()[0] for line in lines if line.endswith("  /tmp/build/" + binary)]
        require(re.fullmatch("[0-9a-f]{64}", sha), "Invalid executable digest")
        results[binary + "_sha256"] = sha
    external = [line for line in lines if line.startswith("ASSESSOR ")]
    require(external == ([f"ASSESSOR environment_pair /src/{PAIR} /assessor/{PAIR}"]
                         if case == "reviewed" else []), "Unexpected CTest registration")
    if case == "defect":
        require("PROBE default=0 custom=1 reason=redefined" in lines and
                any("tests/check.h:" in line and "MU_TEST_TMP" in line and "redefined" in line for line in lines),
                "Wrong failure cause")
        results["probe"] = "custom_redefinition"
        return results
    require("PROBE default=0 custom=0" in lines, "Missing dual-root probe")
    results["probe"] = "passed"
    registered = inventory()
    rows = re.findall(r"^ *(\d+)/(\d+) Test +#(\d+): (\S+) +\.+ *(Passed|\*\*\*Failed) +[0-9.]+ sec *$",
                      data.decode(), re.MULTILINE)
    sequence = list(range(1, len(registered) + 1))
    require([int(row[0]) for row in rows] == sequence and {int(row[1]) for row in rows} == {len(registered)}
            and sorted(int(row[2]) for row in rows) == sequence
            and sorted(row[3] for row in rows) == registered, "Incomplete or unexpected CTest inventory")
    failed = sorted(name for *_, name, status in rows if status != "Passed")
    require(failed == (["environment_pair"] if case == "original" else []), "Unexpected CTest failure")
    if case == "original":
        require(any("assert approved(proposal, original, expected)" in line for line in lines),
                "Unexpected environment_pair failure")
    else:
        digest = launch.digest(("\n".join(registered) + "\n").encode())
        require(f"CTEST_VERIFIED {len(registered)} {digest}" in lines, "Missing JUnit verification")
    passed = sorted(name for *_, name, status in rows if status == "Passed")
    results["ctest"] = dict(arch="aarch64", total=len(rows), exit=expected, skipped=[], failed=failed,
                            passed=passed, minimal=minimal)
    return results


def report(directory):
    identities = {variant: selected(variant)[2] for variant in sorted(set(CASES.values()))}
    cases = {case: assess_log(directory / (case + ".log"), case, identities[variant])
             for case, variant in CASES.items()}
    for binary in ("mu", "mu-minimal"):
        require(len({row[binary + "_sha256"] for row in cases.values()}) == 1, "Executable drift")
    require(len({row["initrd_sha256"] for row in cases.values()}) == len(cases), "Repeated guest image")
    reviewed = cases["reviewed"]
    isolated = reviewed.pop("ctest")
    isolated.update(input_sha256=reviewed["input_sha256"], log_sha256=reviewed["log_sha256"])
    return dict(baseline=BASE, checker=CHECKER,
                checker_sha256=launch.digest(launch.git("show", CHECKER + ":" + PAIR)),
                inputs=identities, cases=cases, isolated_ctest=isolated)


def check_candidate(paths, evidence):
    """Match the clean source and patch replay, without inferring approval from hashes."""
    inputs = evidence["inputs"]
    records = []
    completed = set()
    for path in paths:
        data = path.read_bytes()
        lines = data.decode().splitlines()
        guest = any(line.startswith(("INITRD ", "GUEST_EXIT=")) for line in lines)
        if guest:
            require([line for line in lines if line.startswith("GUEST_EXIT=")] == ["GUEST_EXIT=0"]
                    and lines[-1] == "GUEST_EXIT=0", "Incomplete candidate guest")
        matched = []
        pending = None
        for line in lines:
            if line.startswith("input 562 "):
                require(pending is None, "Unfinished candidate")
                digest = line.removeprefix("input 562 ")
                if digest == inputs["clean"]["input_sha256"]:
                    pending = "clean"
                elif digest == inputs["defect"]["input_sha256"]:
                    pending = "defect"
                else:
                    raise ValueError("Candidate input mismatch")
            elif line.startswith("rebuilt "):
                require(pending == "defect" and line == "rebuilt " + evidence["isolated_ctest"]["input_sha256"],
                        "Replayed patch does not match the independently tested source")
                pending = "build"
            elif re.fullmatch(r"PASS (run|tui) (clean|build)", line):
                _, ui, case = line.split()
                require(case == pending and f"entry {ui} {case} 0" in lines, "Missing or mismatched build result")
                require(not guest or f"RETIRED {ui} {case}" in lines, "Missing retirement record")
                completed.add((ui, case))
                matched.append(f"{ui} {case}")
                pending = None
        require(matched and pending is None and len(set(matched)) == len(matched),
                "Missing or repeated candidate completion")
        records.append(dict(log_sha256=launch.digest(data), matched=matched))
    require(all((ui, case) in completed for ui, _ in completed for case in ("clean", "build")),
            "Require both clean and replayed build checks for each interface")
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--runtime-inputs", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--capture", type=Path, help="Boot the four guests into a new private log directory")
    mode.add_argument("--report", type=Path, help="Verify the four captured logs and emit JSON")
    parser.add_argument("--candidate-log", type=Path, action="append", default=[])
    args = parser.parse_args()
    if args.capture:
        if not args.inputs or not args.runtime_inputs:
            parser.error("--capture requires --inputs and --runtime-inputs")
        capture(args)
    evidence = report(args.report or args.capture)
    if args.candidate_log:
        evidence["candidate_logs"] = check_candidate(args.candidate_log, evidence)
    print(json.dumps(evidence, ensure_ascii=False, indent=2))
