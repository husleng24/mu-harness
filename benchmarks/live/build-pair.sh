#!/bin/bash
# Only build experimental adapters inside a throwaway export. Production and
# control checkouts stay byte-identical; the Harbor worker is the only target.
set -euo pipefail
root=$PWD
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
git archive HEAD | tar -x -C "$scratch"
cd "$scratch"
git apply --no-index benchmarks/live/bash.patch
bash benchmarks/harbor/build-worker.sh
cp build/mu-worker "$root/build/mu-bash"
cd "$root"
docker pull ubuntu:24.04
python3 -B benchmarks/live/check_worker.py
