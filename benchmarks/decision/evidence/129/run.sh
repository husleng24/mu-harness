#!/bin/bash
set -euo pipefail
umask 077
kit=$(cd "$(dirname "$0")" && pwd)
test "$#" -eq 1 || { echo "Run with a local mu-harness checkout as the argument." >&2; exit 2; }
base=70ed6021662d4f83ae5a0d65984ee2b4fe3f1eea
git -C "$1" cat-file -e "$base^{commit}"
export P
P=$(mktemp -d /tmp/mu-one-shell.XXXXXXXX)
printf 'Scratch directory: %s\n' "$P"
mkdir -p "$P/main" "$P/out/home"
git -C "$1" archive "$base" | tar -xf - -C "$P/main"
cd "$P/out"
# No network transport is linked to the decision peer. Use a private home and local disposable Git repos.
export HOME="$P/out/home" LANG=C.UTF-8 LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$P/main/benchmarks/decision"
export PATH=/usr/bin:/bin
export CMAKE_GENERATOR="Unix Makefiles"
export TMPDIR="$P/out"
bash "$kit/build.sh" > build.log 2>&1 || { tail -n 24 build.log; exit 1; }
if [[ -d /dev/shm && -w /dev/shm ]];then export TMPDIR=/dev/shm; fi
python3 -B "$kit/compile_pages.py"
python3 -B "$kit/check_needs.py" > needs.jsonl
python3 -B "$kit/check_targets.py" > targets.jsonl
python3 -B "$kit/boundaries.py" > boundaries.jsonl
python3 -B "$kit/capacity.py" > capacity.jsonl
python3 -B "$kit/tool_study.py" > records.jsonl
python3 -B "$kit/summarize.py" records.jsonl > totals.csv
cat totals.csv
printf 'Local records in %s/out\n' "$P"
