#!/bin/bash
set -euo pipefail
test "$GITHUB_ACTIONS" = true && test "$RUNNER_ENVIRONMENT" = github-hosted || exit 1
if ! dpkg -s libcurl4-openssl-dev libssl-dev python3-venv >/dev/null 2>&1; then
    sudo apt-get update -qq
    sudo apt-get install -y --no-install-recommends libcurl4-openssl-dev libssl-dev python3-venv
fi
cmake -S benchmarks/decision/behavior -B build-probe -DCMAKE_BUILD_TYPE=Release
cmake --build build-probe --target behavior_peer --parallel 3
sha256sum build-probe/behavior_peer
