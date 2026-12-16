#!/bin/sh
# Compare the working tree with an archived baseline. Only the benchmark
# drivers are shared. The baseline's libraries, CLI and tests stay intact.
set -eu
if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
    echo "Usage: sh benchmarks/decision/regress.sh NEW_OUTPUT [BASE_COMMIT]" >&2
    exit 2
fi
ref=02d0bbc4244dbea7a36314fa5d1cb804f4949614
if [ "$#" -eq 2 ]; then ref=$2; fi
base=$(git rev-parse --verify "$ref^{commit}")
mkdir "$1"
out=$(cd "$1" && pwd)
mkdir "$out/source"
echo "$base" > "$out/base.txt"
git archive -o "$out/base.tar" "$base"
tar -xf "$out/base.tar" -C "$out/source"
rm "$out/base.tar"
cp benchmarks/decision/replay.c benchmarks/decision/peer.c "$out/source/benchmarks/decision/"
for version in before after; do
    source=.
    if [ "$version" = before ]; then source="$out/source"; fi
    build="$out/$version"
    cmake -S "$source" -B "$build" -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_CODEX=ON -DMU_BUILD_STORE=ON
    cmake --build "$build"
    cmake --build "$build" --target decision_peer
    ctest --test-dir "$build" --output-on-failure -R '^(memory|session|run_memory|decision_.*)$'
    "$build/decision_wire" > "$out/$version-wire.jsonl"
done
for storage in volatile sqlite; do
    python3 -B benchmarks/decision/history.py "$out/after/decision_replay" "$storage" --controls \
        --before "$out/before/decision_replay" --output "$out/history"
    python3 -B benchmarks/decision/history.py "$out/after/decision_replay" "$storage" --controls \
        --before "$out/before/decision_replay" --output "$out/balanced" --balanced
    python3 -B benchmarks/decision/history.py "$out/after/decision_replay" "$storage" --controls \
        --before "$out/before/decision_replay" --output "$out/validation" --validation
done
python3 -B benchmarks/decision/budget.py "$out/before/decision_peer" "$out/after/decision_peer" "$out/budget.jsonl"
python3 -B benchmarks/decision/budget.py "$out/before/decision_peer" "$out/after/decision_peer" "$out/ranges.jsonl" --ranges
