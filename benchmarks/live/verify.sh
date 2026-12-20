#!/bin/bash
# Rebuild all published CSVs from redacted GitHub run metadata. No network or key.
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
cd "$scratch"
for archive in "$src"/evidence/*.jsonl.gz; do
  name=${archive##*/}
  gzip -dc "$archive" > "${name%.gz}"
done
report() { python3 -B "$src/report.py" "$@"; }
report 48996013523.jsonl 48997499044.jsonl
report --study command 49059279745.jsonl
report --study capture --inventory 49063836504.jsonl
report --study capture 49063836504.jsonl 49071051753.jsonl
report --study prompt 49077753321.jsonl
report --study budget 49086530202.jsonl
report --study memory --inventory 49092402629.jsonl
report --study memory 49092402629.jsonl 49098194005.jsonl
report --study output 49119782769.jsonl
report --study position --inventory 49126065236.jsonl
report --study position 49126065236.jsonl 49224729712.jsonl
report --study search 49228813729.jsonl
report --study progress 49238882621.jsonl
report --study path 49280690771.jsonl
report --study reading 49297257654.jsonl
report --study parity --inventory 49455086940.jsonl
report --study parity 49455086940.jsonl 49476191060.jsonl
report --study compressor 49513801962.jsonl
report --study reminder 49769986022.jsonl
python3 -B "$src/long_report.py" --preflight 50333142293.jsonl
python3 -B "$src/long_report.py" 50338355473.jsonl > long-trials.csv
python3 -B "$src/delivery_report.py" --preflight 50438765573.jsonl
python3 -B "$src/delivery_report.py" 50439143486.jsonl > delivery-trials.csv
python3 -B "$src/localization_report.py" --preflight 50609025736.jsonl
python3 -B "$src/localization_report.py" --preflight 50609823494.jsonl
python3 -B "$src/localization_report.py" --preflight 50614507530.jsonl
python3 -B "$src/localization_report.py" 50610413944.jsonl > localization-trials.csv
# Keep the verifier's three booleans separate from the runner's original events.
python3 -B - "$src/evidence/49513801962-checks.jsonl" <<'PY'
import json, sys
from pathlib import Path
trials = Path('49513801962.jsonl').read_text().splitlines()
receipts = Path(sys.argv[1]).read_text().splitlines()
if len(trials) != len(receipts):
    raise SystemExit('Incomplete compressor verifier evidence')
for trial, receipt in zip(map(json.loads, trials), map(json.loads, receipts)):
    checks = receipt.pop('checks')
    if (receipt != dict(client=trial['client'], sample=trial['sample'])
            or set(checks) != {'exists', 'matches', 'size_ok'}
            or not all(type(value) is bool for value in checks.values())
            or all(checks.values()) != trial['reward']):
        raise SystemExit('Compressor verifier evidence disagrees with the trial')
PY
for csv in "$src"/*.csv; do
  cmp "$csv" "${csv##*/}"
done
echo 'All trial tables and interruption inventories match.'
