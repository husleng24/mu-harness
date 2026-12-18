#!/bin/bash
# Only for fresh hosted runners. Build against the supplied checkout(s).
set -euo pipefail
test "$GITHUB_ACTIONS" = true && test "$RUNNER_ENVIRONMENT" = github-hosted || exit 1
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends libcurl4-openssl-dev libssl-dev python3-venv
for tree in "$@"; do
    cmake -S benchmarks/decision/feedback -B "$tree/build" -DCMAKE_BUILD_TYPE=Release -DMU_SOURCE="$(realpath "$tree")"
    cmake --build "$tree/build" --target feedback_peer --parallel 3
done
