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
for csv in "$src"/*.csv; do
  cmp "$csv" "${csv##*/}"
done
echo 'All trial tables and interruption inventories match.'
