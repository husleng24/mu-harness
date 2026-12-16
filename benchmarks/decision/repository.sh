#!/bin/sh
# Exercise both production CLIs on a fixed source tree. Never contact a model.
set -eu
if [ "$#" -ne 2 ]; then
    echo "Usage: sh benchmarks/decision/repository.sh NEW_OUTPUT BASE_COMMIT" >&2
    exit 2
fi
base=$(git rev-parse --verify "$2^{commit}")
mkdir "$1"
out=$(cd "$1" && pwd)
mkdir "$out/source"
echo "$base" > "$out/base.txt"
git archive -o "$out/base.tar" "$base"
tar -xf "$out/base.tar" -C "$out/source"
rm "$out/base.tar"
bench=benchmarks/decision
for version in before after; do
    source=.
    if [ "$version" = before ]; then source="$out/source"; fi
    build="$out/$version"
    cmake -S "$source" -B "$build" -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_CODEX=ON -DMU_BUILD_STORE=ON
    cmake --build "$build" --target decision_peer test_decision_tools test_session
    ctest --test-dir "$build" --output-on-failure -R '^(decision_repository|decision_tools|session)$'
done
for budget in 4 5; do
    for label in before after keep window; do
        peer="$out/after/decision_peer"
        mode=default
        case "$label" in
            before) peer="$out/before/decision_peer" ;;
            keep|window) mode=$label ;;
        esac
        echo "$label"
        python3 -B "$bench/repository.py" "$out/source" "$peer" "$mode" "$budget" "$out/$label-$budget.jsonl"
    done
done
python3 -B "$bench/repository_ranges.py" "$out/source" "$out/before/decision_peer" "$out/after/decision_peer" "$out/ranges.jsonl"
python3 -B "$bench/freshness.py" "$out/source" "$out/before/decision_peer" "$out/after/decision_peer" "$out/freshness.jsonl"
