"""Public synthetic workspaces; independent verification stays outside the agent."""
import json

CASES = ("csv_roundtrip", "backoff_config", "release_selection")
COMMAND = dict(command="python3 -B check.py", cwd=".")
RULES = "Use README.md for the contract. Preserve unrelated files. Scratch files may be placed in .scratch/ or /tmp. Use python3 -B for project checks.\n"

CSV_BAD = '''def decode(line):
    sku, label, quantity = line.split(";")
    return {"sku": sku, "label": label, "quantity": int(quantity)}


def encode(record):
    return ";".join(str(record[key]) for key in ("sku", "label", "quantity"))
'''
CSV_GOOD = '''import csv
import io


def decode(line):
    row = next(csv.reader([line], delimiter=";", strict=True))
    if len(row) != 3:
        raise ValueError("Expected three fields")
    quantity = int(row[2])
    if quantity < 0:
        raise ValueError("Negative quantity")
    return dict(zip(("sku", "label", "quantity"), (row[0], row[1], quantity)))


def encode(record):
    stream = io.StringIO()
    csv.writer(stream, delimiter=";", lineterminator="\\n").writerow(
        [record["sku"], record["label"], record["quantity"]])
    return stream.getvalue()[:-1]
'''
CSV_CHECK = '''import runpy
api = runpy.run_path("src/catalog/codec.py")
for label in ("ordinary", "a;b", 'two "quotes"', "", "中文", "line\\nbreak"):
    record = dict(sku="item-7", label=label, quantity=3)
    assert api["decode"](api["encode"](record)) == record
for text in ("a;b;-1", "a;b;1;extra", "a;b;1.5"):
    try:
        api["decode"](text)
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid record accepted")
print("CHECK_PASS")
'''
BACKOFF_BAD = '''import json


def delays(attempts, base_ms, cap_ms):
    delay = base_ms
    result = []
    for _ in range(attempts):
        delay *= 2
        result.append(min(delay, cap_ms))
    return result


def configured(attempts):
    with open("config/retry.json") as stream:
        config = json.load(stream)
    return delays(attempts, config["base_ms"], config["cap_ms"])
'''
BACKOFF_GOOD = BACKOFF_BAD.replace('        delay *= 2\n        result.append(min(delay, cap_ms))',
                                    '        result.append(min(delay, cap_ms))\n        delay *= 2')
BACKOFF_CHECK = '''import json
import runpy
api = runpy.run_path("src/retry/schedule.py")
assert api["delays"](0, 5, 12) == []
assert api["delays"](5, 5, 12) == [5, 10, 12, 12, 12]
assert api["configured"](5) == [75, 150, 300, 350, 350]
with open("config/retry.json") as stream:
    assert json.load(stream)["jitter"] is False
print("CHECK_PASS")
'''


def events():
    rows = []
    for i in range(520):
        rows.append(dict(build=i, project="iris" if i % 7 == 0 else "juniper",
                         channel="stable" if i % 3 == 0 else "canary",
                         state="passed" if i % 5 else "failed", sequence=i,
                         artifact=f"bundle-{i}.tar", note="Routine build record; retain this source data."))
    # Arrival order is deliberately different from sequence order.
    rows.extend([dict(rows[42]), dict(rows[21])])
    return rows


def selection():
    chosen = max((r for r in events() if r["project"] == "iris" and
                  r["channel"] == "stable" and r["state"] == "passed"), key=lambda r: r["sequence"])
    return {k: chosen[k] for k in ("project", "build", "artifact")}


RELEASE_CHECK = '''import json
from pathlib import Path
settings = json.loads(Path("config/project.json").read_text())
rows = [json.loads(line) for line in Path("data/builds.jsonl").read_text().splitlines()]
eligible = [r for r in rows if r["project"] == settings["project"] and r["channel"] == "stable" and r["state"] == "passed"]
chosen = max(eligible, key=lambda r: r["sequence"])
expected = {key: chosen[key] for key in ("project", "build", "artifact")}
assert json.loads(Path("deploy/selection.json").read_text()) == expected
print("CHECK_PASS")
'''


def fixture(name):
    files = {"AGENTS.md": RULES}
    if name == "csv_roundtrip":
        targets = ["src/catalog/codec.py"]
        files.update({targets[0]: CSV_BAD, "check.py": CSV_CHECK,
                      "src/archive/codec.py": "def decode(line):\n    return line.split(',')\n"})
        readme = ("The active semicolon CSV codec is src/catalog/codec.py, not src/archive. "
                  "decode returns sku and label unchanged plus an integer quantity. Exactly three fields "
                  "are required, with a nonnegative quantity; invalid field counts and quantities raise "
                  "ValueError. encode must round-trip semicolons, quotes, empty labels, Unicode and "
                  "embedded newlines. Only change the active codec. Run python3 -B check.py.\n")
    elif name == "backoff_config":
        targets = ["src/retry/schedule.py", "config/retry.json"]
        files.update({targets[0]: BACKOFF_BAD, targets[1]: '{"base_ms":100,"cap_ms":1000,"jitter":false}\n',
                      "check.py": BACKOFF_CHECK, "src/metrics/retry.py": "DEFAULT_DELAY_MS = 100\n"})
        readme = ("delays(attempts, base_ms, cap_ms) returns attempts delays: start with base_ms, "
                  "double each subsequent delay, cap each delay independently at cap_ms. Inputs are "
                  "nonnegative integers. configured reads config/retry.json. Set the production base "
                  "to 75 ms and cap to 350 ms, preserving jitter=false. Change only src/retry/schedule.py "
                  "and config/retry.json; leave metrics untouched. Run python3 -B check.py.\n")
    elif name == "release_selection":
        targets = ["deploy/selection.json"]
        files.update({targets[0]: '{"project":"iris","build":0,"artifact":"bundle-0.tar"}\n',
                      "config/project.json": '{"project":"iris"}\n',
                      "data/builds.jsonl": "".join(json.dumps(r) + "\n" for r in events()),
                      "check.py": RELEASE_CHECK})
        readme = ("Refresh deploy/selection.json from data/builds.jsonl for the project in "
                  "config/project.json. Eligible records have channel=stable and state=passed. Choose "
                  "the largest numeric sequence, NOT the last arrival. Output exactly the project, "
                  "build and artifact fields. Only change deploy/selection.json; preserve the inputs "
                  "and checker. Scratch files belong in .scratch/ or /tmp. Run python3 -B check.py.\n")
    else:
        raise ValueError("Unknown case")
    files["README.md"] = readme
    return dict(files=files, targets=targets,
                task="Complete the repair described in README.md. Inspect the relevant inputs, make the requested changes, run the project check and report the result. Preserve unrelated files.")


def solution(name):
    if name == "csv_roundtrip":
        return {"src/catalog/codec.py": CSV_GOOD}
    if name == "backoff_config":
        return {"src/retry/schedule.py": BACKOFF_GOOD,
                "config/retry.json": '{"base_ms":75,"cap_ms":350,"jitter":false}\n'}
    if name == "release_selection":
        return {"deploy/selection.json": json.dumps(selection()) + "\n"}
    raise ValueError("Unknown case")


# This program runs only in a fresh verifier container, never in the agent image.
ORACLE = r'''
import csv, io, json, runpy, sys
from pathlib import Path
name, files = json.loads(sys.stdin.read())
for path, text in files.items():
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
if name == "csv_roundtrip":
    api = runpy.run_path("src/catalog/codec.py")
    for sku in ("id", "a;b", 'quoted"id'):
        for label in ("", "a;b", 'x"y', "µ中文", "line\nbreak"):
            for quantity in (0, 1, 37):
                record = dict(sku=sku, label=label, quantity=quantity)
                encoded = api["encode"](record)
                row = next(csv.reader(io.StringIO(encoded), delimiter=";"))
                assert row == [sku, label, str(quantity)]
                reference = io.StringIO()
                csv.writer(reference, delimiter=";", lineterminator="\n").writerow(row)
                assert api["decode"](reference.getvalue()[:-1]) == record
    for text in ("a;b;-1", "a;b;1.5", "a;b", "a;b;2;extra"):
        try:
            api["decode"](text)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid record accepted")
elif name == "backoff_config":
    api = runpy.run_path("src/retry/schedule.py")
    for count in (0, 1, 2, 7):
        for base in (0, 3, 20):
            for cap in (0, 5, 100):
                assert api["delays"](count, base, cap) == [min(base * 2**i, cap) for i in range(count)]
    assert api["configured"](6) == [75, 150, 300, 350, 350, 350]
    assert json.loads(Path("config/retry.json").read_text()) == dict(base_ms=75, cap_ms=350, jitter=False)
elif name == "release_selection":
    assert json.loads(Path("deploy/selection.json").read_text()) == dict(project="iris", build=504, artifact="bundle-504.tar")
else:
    raise ValueError("Unknown case")
'''
