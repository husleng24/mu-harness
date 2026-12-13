#!/bin/bash
# Only build experimental adapters inside a throwaway export. Production and
# control checkouts stay byte-identical; the Harbor worker is the only target.
set -euo pipefail
root=$PWD
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
git archive HEAD | tar -x -C "$scratch"
cd "$scratch"
case "$1" in
  command)
    git apply --no-index benchmarks/live/bash.patch
    bash benchmarks/harbor/build-worker.sh
    cp build/mu-worker "$root/build/mu-bash"
    ;;
  prompt)
    git apply --no-index benchmarks/live/prompt.patch
    bash benchmarks/harbor/build-worker.sh
    cp build/mu-worker "$root/build/mu-short"
    ;;
  budget)
    cp "$root/build/mu-worker" "$root/build/mu-20"
    git apply --no-index benchmarks/live/budget.patch
    bash benchmarks/harbor/build-worker.sh
    cp build/mu-worker "$root/build/mu-40"
    ;;
  memory)
    git apply --no-index benchmarks/live/memory.patch
    bash benchmarks/harbor/build-worker.sh
    cp build/mu-worker "$root/build/mu-memory"
    ;;
  capture)
    git apply --no-index benchmarks/live/capture.patch
    for kib in 2 16 64; do
      # Each arm gets a fresh CMake cache and the same worst-case reservations.
      CFLAGS="-DMU_PROCESS_CAPTURE_CAP=$((kib*1024))" bash benchmarks/harbor/build-worker.sh
      cp build/mu-worker "$root/build/mu-${kib}k"
      mv build "build-$kib"
    done
    ;;
  *) exit 2 ;;
esac
cd "$root"
docker pull ubuntu:24.04
python3 -B benchmarks/live/check_worker.py "$1"
