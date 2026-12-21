#!/bin/bash
# Configure only the real CLI and this disposable, offline transport.
set -euo pipefail
test "$GITHUB_ACTIONS" = true && test "$RUNNER_ENVIRONMENT" = github-hosted || exit 1
if ! dpkg -s libcurl4-openssl-dev libssl-dev libsqlite3-dev python3-venv zlib1g-dev >/dev/null 2>&1; then
    sudo apt-get update -qq
    sudo apt-get install -y --no-install-recommends libcurl4-openssl-dev libssl-dev libsqlite3-dev python3-venv zlib1g-dev
fi
cmake -S benchmarks/decision/experience -B probe -DCMAKE_BUILD_TYPE=Release
cmake --build probe --target experience_peer mu --parallel 3
sha256sum probe/experience_peer probe/harness/mu
