#!/bin/bash
# In a disposable checkout, emit the study control as build/mu-worker
# and its paired workers alongside it. No production sources are modified.
set -euo pipefail
root=$PWD
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
# Take the same local sources for every arm, including uncommitted changes.
tar -cf - CMakeLists.txt cmake adapters app examples include mukernel tests third_party \
  benchmarks/harbor/{build-worker.sh,worker.c} benchmarks/decision/replay.c benchmarks/live/*.patch | tar -x -C "$scratch"
cd "$scratch"
# Archived controls predate the argv hint. Rebuild the baseline in the
# disposable export, with a separate CMake cache for the variable-size arms.
if [ "$1" != reminder ]; then
  python3 -B "$root/benchmarks/live/tool_hints.py" mu-worker \
    < "$root/adapters/tools/local_tools.c" > adapters/tools/local_tools.c
fi
cp adapters/tools/local_tools.c control.c
bash benchmarks/harbor/build-worker.sh
mv build control-build
mkdir -p "$root/build"
case "$1" in
  reading|extra|parity|compressor)
    variants=(mu-read-path mu-read-range mu-files)
    if [ "$1" = parity ]; then variants=(mu-path mu-files); fi
    if [ "$1" = extra ]; then variants=(mu-extra mu-argv mu-check); fi
    if [ "$1" = compressor ]; then variants=(mu-check); fi
    for variant in "${variants[@]}"; do
      python3 -B "$root/benchmarks/live/tool_hints.py" "$variant" \
        < control.c > adapters/tools/local_tools.c
      bash benchmarks/harbor/build-worker.sh
      cp build/mu-worker "$root/build/$variant"
    done
    ;;
  path)
    # Both interventions start from the control. Never stack the patches.
    for variant in path feedback; do
      git apply --no-index "benchmarks/live/$variant.patch"
      bash benchmarks/harbor/build-worker.sh
      cp build/mu-worker "$root/build/mu-$variant"
      git apply --no-index --reverse "benchmarks/live/$variant.patch"
    done
    ;;
  progress)
    # The original comparison checkout is pinned independently of the candidate.
    test "$(git -C "$root/original" rev-parse HEAD)" = 09759eb0bf55ce1b3df194465337e8742ae8f5c3
    (cd "$root/original" && bash benchmarks/harbor/build-worker.sh)
    cp "$root/original/build/mu-worker" "$root/build/mu-original"
    git apply --no-index benchmarks/live/progress.patch
    bash benchmarks/harbor/build-worker.sh
    cp build/mu-worker "$root/build/mu-guided"
    ;;
  output|search)
    # A single binary serves both arms. Only the parent-selected request
    # ceiling or the worker's discovery switch changes.
    test -x control-build/mu-worker
    ;;
  command)
    git apply --no-index benchmarks/live/bash.patch
    bash benchmarks/harbor/build-worker.sh
    cp build/mu-worker "$root/build/mu-bash"
    ;;
  prompt|batch)
    git apply --no-index "benchmarks/live/$1.patch"
    bash benchmarks/harbor/build-worker.sh
    if [ "$1" = prompt ]; then
      cp build/mu-worker "$root/build/mu-short"
    else
      cp build/mu-worker "$root/build/mu-batch"
    fi
    ;;
  budget)
    cp control-build/mu-worker "$root/build/mu-20"
    git apply --no-index benchmarks/live/budget.patch
    bash benchmarks/harbor/build-worker.sh
    cp build/mu-worker "$root/build/mu-40"
    ;;
  reminder)
    # Keep the current argv guidance in both arms. Only the disposable
    # candidate exposes the reservation to its main Chat projection.
    git apply --no-index benchmarks/live/reminder.patch
    bash benchmarks/harbor/build-worker.sh
    cp build/mu-worker "$root/build/mu-reminder"
    cmake -S . -B session-test -DMU_BUILD_MEMORY=ON
    cmake --build session-test --target test_session --parallel 3
    ctest --test-dir session-test -R '^session$' --no-tests=error --output-on-failure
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
  position)
    for head in 2048 0 1024; do
      CFLAGS="-DMU_EXPERIMENT_HEAD_BYTES=$head" bash benchmarks/harbor/build-worker.sh
      cp build/mu-worker "$root/build/mu-head-$head"
      mv build "build-$head"
    done
    ;;
  *) exit 2 ;;
esac
cp control-build/mu-worker "$root/build/mu-worker"
cd "$root"
docker image inspect ubuntu:24.04 >/dev/null 2>&1 || docker pull ubuntu:24.04
python3 -B benchmarks/live/check_worker.py "$1"
