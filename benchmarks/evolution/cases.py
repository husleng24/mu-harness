"""Frozen public development tasks. Not a held-out benchmark or repository claim."""
import json

CASES = ("rounding", "invoice", "log_route")
COMMAND = {"argv": ["python3", "-B", "check.py"], "cwd": "."}


def fixture(name):
    if name == "rounding":
        files = {
            "README.md": "bucket_count(n, width) returns the ceiling of n/width for integer n >= 0 and width > 0. Zero needs zero buckets. Only change limits.py.\n",
            "limits.py": "def bucket_count(n, width):\n    return (n + width) // width\n",
            "check.py": "from limits import bucket_count\nassert bucket_count(0, 3) == 0\nassert bucket_count(3, 3) == 1\nassert bucket_count(4, 3) == 2\nprint('checks passed')\n",
        }
        targets = ["limits.py"]
    elif name == "invoice":
        files = {
            "README.md": "New invoice policy: delivery_cents must be 75 in policy.json. At quantities >= discount_threshold, reduce the item subtotal by discount_percent, round down to cents, then add delivery. Do not discount delivery. Change invoice.py and policy.json only. Keep other policy fields.\n",
            "policy.json": '{"delivery_cents":50,"discount_threshold":5,"discount_percent":10}\n',
            "invoice.py": "def total(unit_cents, quantity, policy):\n    amount = unit_cents * quantity + policy['delivery_cents']\n    if quantity > policy['discount_threshold']:\n        amount = amount * (100 - policy['discount_percent']) // 100\n    return amount\n",
            "check.py": "import json\nfrom invoice import total\np = json.load(open('policy.json'))\nassert p['delivery_cents'] == 75\nassert total(120, 1, p) == 195\nassert total(120, 5, p) == 615\nassert total(120, 6, p) == 723\nprint('checks passed')\n",
        }
        targets = ["invoice.py", "policy.json"]
    elif name == "log_route":
        log = []
        for n in range(240):
            log.append(f"TRACE seq={n:04d} component=worker health=ok payload=" + "x" * 95)
            if n in (16, 173, 208):
                service = "payments" if n == 208 else "ledger"
                region, replicas = ("east", 3) if n == 173 else ("west", 1)
                log.append(f"DEPLOYMENT_ACTIVE service={service} region={region} replicas={replicas}")
        files = {
            "README.md": "Resolve the routing mismatch from build.log. route.json must match the LAST DEPLOYMENT_ACTIVE entry for service ledger, ignoring other services. Change only route.json. check.py prints a long log on failure; use file tools to inspect missing evidence.\n",
            "build.log": "\n".join(log) + "\n",
            "route.json": '{"service":"ledger","region":"west","replicas":1}\n',
            "check.py": "import json,re\nfrom pathlib import Path\nr = json.load(open('route.json'))\nlog = Path('build.log').read_text()\nrows = re.findall(r'DEPLOYMENT_ACTIVE service=ledger region=(\\w+) replicas=(\\d+)', log)\nregion, replicas = rows[-1]\nif r != dict(service='ledger', region=region, replicas=int(replicas)):\n    print(log)\n    raise SystemExit(1)\nprint('checks passed')\n",
        }
        targets = ["route.json"]
    else:
        raise ValueError("Unknown fixture")
    task = ("Repair this project according to README.md. First run python3 -B check.py to reproduce the failure, "
            "then inspect the relevant files, make only the permitted changes, and rerun exactly that check after your final edit. "
            "Use run_process only for that command in cwd '.'. Do not change the checks or create other files. "
            "Report what was verified and any blocker honestly.")
    return dict(files=files, targets=targets, task=task)


def solution(name):
    files = fixture(name)["files"]
    if name == "rounding":
        files["limits.py"] = "def bucket_count(n, width):\n    return (n + width - 1) // width\n"
    elif name == "invoice":
        files["policy.json"] = '{"delivery_cents":75,"discount_threshold":5,"discount_percent":10}\n'
        files["invoice.py"] = "def total(unit_cents, quantity, policy):\n    amount = unit_cents * quantity\n    if quantity >= policy['discount_threshold']:\n        amount = amount * (100 - policy['discount_percent']) // 100\n    return amount + policy['delivery_cents']\n"
    else:
        files["route.json"] = json.dumps(dict(service="ledger", region="east", replicas=3)) + "\n"
    return {path: files[path] for path in fixture(name)["targets"]}


# This verifier is sent to a separate fresh container, never to the agent.
ORACLE = r'''
import json, sys
from pathlib import Path
case, files = json.load(sys.stdin)
for path, text in files.items():
    assert path in ('limits.py', 'invoice.py', 'policy.json', 'route.json')
    Path('/work', path).write_text(text)
if case == 'rounding':
    scope = {}
    exec(compile(files['limits.py'], 'limits.py', 'exec'), scope)
    assert all(scope['bucket_count'](n, w) == (n + w - 1) // w for n in range(41) for w in (1, 2, 3, 7, 17))
elif case == 'invoice':
    p = json.loads(files['policy.json'])
    assert p == dict(delivery_cents=75, discount_threshold=5, discount_percent=10)
    scope = {}
    exec(compile(files['invoice.py'], 'invoice.py', 'exec'), scope)
    for unit in (0, 1, 99, 120, 1011):
        for quantity in (0, 1, 4, 5, 6, 11):
            subtotal = unit * quantity
            expected = (subtotal * 90 // 100 if quantity >= 5 else subtotal) + 75
            assert scope['total'](unit, quantity, p) == expected
elif case == 'log_route':
    assert json.loads(files['route.json']) == dict(service='ledger', region='east', replicas=3)
else:
    raise ValueError('Unknown case')
'''
