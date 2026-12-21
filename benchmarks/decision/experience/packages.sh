#!/bin/bash
# All dependencies come from Ubuntu. Unrelated package feeds preinstalled
# on hosted runners must not gate offline replay of a completed experiment.
set -euo pipefail
test "$GITHUB_ACTIONS" = true && test "$RUNNER_ENVIRONMENT" = github-hosted || exit 1
if dpkg -s "$@" >/dev/null 2>&1; then exit 0; fi
sources=(-o Dir::Etc::sourcelist=/etc/apt/sources.list.d/ubuntu.sources -o Dir::Etc::sourceparts=-)
sudo apt-get "${sources[@]}" update -qq
sudo apt-get "${sources[@]}" install -y --no-install-recommends "$@"
