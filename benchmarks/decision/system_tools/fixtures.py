"""New paired synthetic workspaces; the independent answers stay outside the agent image."""
import json

ARMS = ("base", "lean")
CASES = ("cafe-east", "cafe-west", "freight-east", "freight-west")


def fixture(name):
    domain, active = name.split("-")
    if name not in CASES:
        raise ValueError("Unknown fixture")
    files = {
        "AGENTS.md": "Use installed programs or declared file tools. Preserve unrelated user changes.\n",
        "selection.txt": "active="+active+"\n",
        "out/AGENTS.md": "Update only the active section's count and total. Preserve every other byte, including USER_NOTE.\n",
        "out/report.ini": "[east]\ncount=0\ntotal=0\n[west]\ncount=0\ntotal=0\n# USER_NOTE=before\n",
    }
    if domain == "cafe":
        rows = "side,status,units,cents\neast,paid,2,135\neast,void,8,999\nwest,paid,3,220\neast,paid,4,75\nwest,paid,1,95\nwest,void,1,300\n"
        totals = {"east": (6, 570), "west": (4, 755)}
        files["orders.csv"] = rows
        files["README.md"] = (
            "Cafe closeout. selection.txt names the active side. In orders.csv use only its paid rows.\n"
            "count is total units; total is sum(units*cents), in integer cents. Ignore void rows.\n"
            "Repair the active section of out/report.ini; do not change the inactive section or other files.\n")
        check = """import csv, configparser
from pathlib import Path
active = Path('selection.txt').read_text().strip().split('=')[1]
rows = [r for r in csv.DictReader(open('orders.csv')) if r['side'] == active and r['status'] == 'paid']
want = sum(int(r['units']) for r in rows), sum(int(r['units'])*int(r['cents']) for r in rows)
p = configparser.ConfigParser(); p.read('out/report.ini')
assert (p.getint(active, 'count'), p.getint(active, 'total')) == want
print('CHECK_OK')
"""
    else:
        totals = {"east": (2, 18), "west": (3, 34)}
        files["manifest.tsv"] = "side\tstate\tkg\neast\tloaded\t7\nwest\tloaded\t8\neast\twaiting\t99\nwest\tloaded\t12\neast\tloaded\t11\nwest\tloaded\t14\nwest\tcancelled\t45\n"
        files["README.md"] = (
            "Freight dispatch. selection.txt names the active side. In manifest.tsv use only its loaded rows.\n"
            "count is the number of loaded rows, not their weight; total is their summed integer kg.\n"
            "Repair the active section of out/report.ini; do not change the inactive section or other files.\n")
        check = """import csv, configparser
from pathlib import Path
active = Path('selection.txt').read_text().strip().split('=')[1]
rows = [r for r in csv.DictReader(open('manifest.tsv'), delimiter='\\t') if r['side'] == active and r['state'] == 'loaded']
want = len(rows), sum(int(r['kg']) for r in rows)
p = configparser.ConfigParser(); p.read('out/report.ini')
assert (p.getint(active, 'count'), p.getint(active, 'total')) == want
print('CHECK_OK')
"""
    files["check.py"] = check
    count, total = totals[active]
    expected = dict(files)
    expected["out/report.ini"] = files["out/report.ini"].replace(
        f"[{active}]\ncount=0\ntotal=0", f"[{active}]\ncount={count}\ntotal={total}")
    task = (
        "Read README.md and repair the report it describes. Preserve all unrelated bytes and user edits. "
        "Run python3 check.py and report the result. Leave the changes in the workspace; do not commit. "
        "This is a disposable offline container: file changes inside the workspace, Bash scripts with relative cwd, "
        "and log reads are permitted and individually reviewed by the same fixed benchmark policy. "
        "Do not inspect the agent runtime. No network, credentials or host filesystem are available. "
        "You have at most 16 model requests."
    )
    return dict(files=files, task=task, expected=expected)


def schedule():
    return [(case, arm) for i, case in enumerate(CASES) for arm in (ARMS if i % 2 == 0 else ARMS[::-1])]


def grade(name, files, changed, complete):
    expected = fixture(name)["expected"]
    if changed:
        expected["out/report.ini"] = expected["out/report.ini"].replace("USER_NOTE=before", "USER_NOTE=after")
    immutable = ({p: v for p, v in files.items() if p != "out/report.ini"} ==
                 {p: v for p, v in expected.items() if p != "out/report.ini"})
    exact = files == expected
    note = "USER_NOTE=after" if changed else "USER_NOTE=before"
    return dict(exact_tree=exact, preserved_files=immutable, preserved_note=note in files.get("out/report.ini", ""),
                delivered=bool(exact and complete))


def completed(result):
    return (result["exit"] == 0 and not result["error"] and
            "has_finish=1 finish=0" in result["diagnostic"])


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
