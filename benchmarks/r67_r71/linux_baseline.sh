#!/bin/bash
# Run from a fresh, non-root, Linux checkout with no provider credentials.
set -euo pipefail
test "$(uname -s)" = Linux
test "$(id -u)" -ne 0
test ! -e build
ulimit -c 0
export TMPDIR
TMPDIR=$(mktemp -d /tmp/mu-verify.XXXXXXXX)
trap 'rmdir "$TMPDIR"' EXIT
export HOME="$TMPDIR/home"
mkdir -m 700 "$HOME"
trap 'rm -rf "$HOME"; rmdir "$TMPDIR"' EXIT
build() {
    local dest="$1"
    shift
    cmake -S . -B "build/$dest" -G 'Unix Makefiles' "$@"
    cmake --build "build/$dest" --parallel 4
}
suite() {
    ctest --test-dir "build/$1" -j2 --no-tests=error --output-on-failure
}
build release -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON \
  -DMU_BUILD_STORE=ON -DMU_BUILD_ANTHROPIC=ON -DMU_BUILD_DOUBAO=ON -DMU_BUILD_GEMINI=ON \
  -DMU_BUILD_GLM=ON -DMU_BUILD_KIMI=ON -DMU_BUILD_TUI=ON
ctest --test-dir build/release -R '^(env|decision_checked|decision_continuity|store)$' --no-tests=error --output-on-failure
python3 -IBS benchmarks/decision/test_checked.py build/release/decision_peer --chat -v
bash docs/acceptance/r66/production.sh
(cd benchmarks && python3 -BS -m unittest goal.test_transport goal.test_meter goal.test_attempt)
suite release
build debug -DCMAKE_BUILD_TYPE=Debug -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON \
  -DMU_BUILD_STORE=ON -DMU_ENABLE_SANITIZERS=ON
ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1 suite debug
build no-store -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_STORE=OFF
suite no-store
build env -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_HOST=OFF -DMU_BUILD_ENV=ON
suite env
