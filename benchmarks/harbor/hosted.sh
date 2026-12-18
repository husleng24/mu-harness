#!/bin/bash
# Prepare a fresh GitHub-hosted VM. Run before any credentialed step.
set -euo pipefail
mkdir results
{
  git rev-parse HEAD
  # Synthetic histories use only the worker and a disposable container.
  if [[ -d upstream ]]; then git -C upstream rev-parse HEAD; fi
  nproc
  free -m
  df -h /
  docker version
  docker compose version
  python3 --version
} | tee results/runner.txt
python3 -m venv "$RUNNER_TEMP/harbor"
"$RUNNER_TEMP/harbor/bin/pip" install -q 'harbor==0.24.0'
echo "$RUNNER_TEMP/harbor/bin" >> "$GITHUB_PATH"

# The MongoDB verifier failed existing tests under a 1024-file soft limit.
if [[ "$TASK" == eicrud-keyset-pagination-cursor ]]; then
  limit=$(docker run --rm --network none ubuntu:24.04 sh -c 'ulimit -n')
  echo "Docker nofile=$limit" >> results/runner.txt
  if [[ "$limit" != unlimited && "$limit" -lt 65536 ]]; then
    config=/etc/docker/daemon.json
    if sudo test -f "$config"; then sudo cat "$config"; else echo '{}'; fi |
      jq '."default-ulimits".nofile = {"Name":"nofile","Soft":65536,"Hard":65536}' > "$RUNNER_TEMP/daemon.json"
    sudo dockerd --validate --config-file="$RUNNER_TEMP/daemon.json"
    sudo install -m 0644 "$RUNNER_TEMP/daemon.json" "$config"
    sudo systemctl restart docker
    docker run --rm --network none ubuntu:24.04 sh -c 'test "$(ulimit -n)" -ge 65536'
  fi
fi
