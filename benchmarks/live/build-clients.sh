#!/bin/bash
# Prepare the two reference CLIs on the hosted VM, before the metered step.
set -euo pipefail
test -z "${BENCH_MODEL_API_KEY+x}"
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
mkdir build/runtime build/pi build/codex
cp benchmarks/live/client.mjs build/runtime/
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD/build:/pkg" -w /pkg \
  node:24-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 sh -ec '
    cp /usr/local/bin/node runtime/
    cp -L /usr/lib/x86_64-linux-gnu/libstdc++.so.6 runtime/
    npm install --before=2026-12-15T03:00:00Z --prefix pi --ignore-scripts --no-audit --no-fund @earendil-works/pi-coding-agent@1.10.0
    node pi/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js --version
    node --version
  '
curl -fsSL --proto '=https' --proto-redir '=https' \
  https://github.com/openai/codex/releases/download/rust-v0.177.4/codex-x86_64-unknown-linux-musl.tar.gz \
  -o "$scratch/codex.tar.gz"
echo "ce7f935d57c42f85e579062da33705e99bd1f88dd174d2abd866db077e63d22c  $scratch/codex.tar.gz" | sha256sum -c -
tar -xOzf "$scratch/codex.tar.gz" codex-x86_64-unknown-linux-musl > build/codex/codex
chmod +x build/codex/codex
build/codex/codex --version | grep -Fx 'codex-cli 0.177.4'

# Read only the pinned data literal. Never run the provider's setup script.
curl -fsSL --proto '=https' --proto-redir '=https' \
  https://cdn.deepseek.com/api-docs/codex-deepseek-setup-en.sh -o "$scratch/setup.txt"
sed -n '/^  cat > .*CODEX_MODELS_JSON/ ,/^CODEX_MODELS_JSON$/p' "$scratch/setup.txt" | sed '1d;$d' > "$scratch/models.json"
echo "b0a3002dc0cfcb66004a9ade8c14fa2d33a07dcefefc7acd0ca0913cf1c06770  $scratch/models.json" | sha256sum -c -
# Direct tools avoid the unsupported custom exec protocol. Keep the provider's
# model instructions and expose the same text-only, offline task as the other arms.
jq '.models |= map(select(.slug == "deepseek-flash") | del(.tool_mode)
    | .input_modalities = ["text"] | .supports_search_tool = false)' "$scratch/models.json" > build/codex/models.json
