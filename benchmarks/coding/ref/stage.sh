#!/bin/bash
# Install a pinned CLI only in the disposable participant image.
set -eu
test "$GITHUB_ACTIONS" = true && test "$RUNNER_ENVIRONMENT" = github-hosted
image=$1
sudo apt-get -o Dir::Etc::sourcelist=/etc/apt/sources.list.d/ubuntu.sources -o Dir::Etc::sourceparts=- update -qq
sudo apt-get -o Dir::Etc::sourcelist=/etc/apt/sources.list.d/ubuntu.sources -o Dir::Etc::sourceparts=- install -y --no-install-recommends fd-find ripgrep
mkdir -p "$image/ref" "$image/bin" "$image/tmp"
cp benchmarks/coding/ref/{peer.mjs,gate.ts} "$image/ref/"
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$image/ref:/ref" -w /ref \
  node:24-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 sh -ec '
    cp /usr/local/bin/node /ref/node
    npm install --before=2026-12-15T03:00:00Z --prefix /ref --ignore-scripts --no-audit --no-fund @earendil-works/pi-coding-agent@1.10.0
    node node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js --version'
mv "$image/ref/node" "$image/usr/bin/node"
cp -L /usr/bin/{rg,env} "$image/usr/bin/"
cp -L /usr/bin/fdfind "$image/usr/bin/fd"
cp -L /bin/bash "$image/bin/"
ln -s bash "$image/bin/sh"
ldd "$image/usr/bin/node" /bin/bash /usr/bin/{rg,fdfind,env} | awk '/^[[:space:]]*\// && !/:$/ {print $1} / => \// {print $3}' |
    sort -u | xargs -r cp -L --parents -t "$image"
