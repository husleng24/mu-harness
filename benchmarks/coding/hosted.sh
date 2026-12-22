#!/bin/bash
# Build both peers with the same fixture and CLI entry point.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true && test "${RUNNER_ENVIRONMENT:-}" = github-hosted || exit 1
mkdir -p results
if ! dpkg -s libcurl4-openssl-dev libssl-dev libsqlite3-dev zlib1g-dev python3-venv >/dev/null 2>&1; then
    src=(-o Dir::Etc::sourcelist=/etc/apt/sources.list.d/ubuntu.sources -o Dir::Etc::sourceparts=-)
    sudo apt-get "${src[@]}" update -qq
    sudo apt-get "${src[@]}" install -y --no-install-recommends libcurl4-openssl-dev libssl-dev libsqlite3-dev zlib1g-dev python3-venv
fi
for arm in control candidate; do
    tree="$PWD"
    if test "$arm" = control; then tree="$PWD/base"; fi
    if [[ $arm == candidate && ${1:-} == replay ]]; then tree="$PWD/frozen"; fi
    git -C "$tree" rev-parse HEAD | tee "results/$arm.sha"
    cmake -S benchmarks/coding -B "build-$arm" -Droot="$tree" -DCMAKE_BUILD_TYPE=Release
    cmake --build "build-$arm" --target coding_peer --parallel 3
done
# Import only the peers, standard Python and their public runtime libraries.
# No credentials, repository mount, fixture answers, compiler or model enter the image.
image=$(mktemp -d)
for arm in control candidate; do
    cp "build-$arm/coding_peer" "$image/$arm"
done
python=$(/usr/bin/python3 -c 'import sys; print(f"python{sys.version_info.major}.{sys.version_info.minor}")')
mkdir -p "$image/usr/bin" "$image/usr/lib" "$image/work" "$image/store"
cp -L /usr/bin/python3 "$image/usr/bin/"
cp -a "/usr/lib/$python" "$image/usr/lib/"
ldd "$image/control" "$image/candidate" /usr/bin/python3 | awk '/^[[:space:]]*\// && !/:$/ {print $1} / => \// {print $3}' |
    sort -u | xargs -r cp -L --parents -t "$image"
bash benchmarks/coding/ref/stage.sh "$image"
tar -C "$image" -cf - . | docker import - coding-peer
if [[ ${1:-} == build ]]; then exit 0; fi
/usr/bin/python3 -B benchmarks/coding/run.py controls
/usr/bin/python3 -B benchmarks/coding/continuation.py
/usr/bin/python3 -B benchmarks/coding/reference.py controls
