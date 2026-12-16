#!/bin/sh
# Run from the repository root with the pinned CATCH runner on PYTHONPATH.
set -eu
if [ "$#" -ne 3 ]; then
    echo "Usage: sh benchmarks/decision/catch.sh BUILD/decision_replay DATASET/data NEW_OUTPUT" >&2
    exit 2
fi
export MU_DECISION_REPLAY="$1" PYTHONDONTWRITEBYTECODE=1
data=$2
out=$3
plugin=benchmarks/decision/catch_route.py
routes="decision keep window plain sliding_window_16k"
mkdir "$out"
sha256sum "$1" "$plugin" > "$out/inputs.sha256"
for split in source_native fresh; do
    for route in $routes; do
        run="$out/$split-$route"
        mkdir "$run"
        policy="$plugin:$route"
        if [ "$route" = sliding_window_16k ]; then policy=$route; fi
        echo "Commit $split $route"
        python3 -m catch_bench.cli commit --track pre --policy "$policy" \
            --trajectories "$data/trajectories/$split.parquet" --out "$run/commits.jsonl"
    done
done
(cd "$out" && sha256sum */commits.jsonl > committed.sha256)
for split in source_native fresh; do
    for route in $routes; do
        run="$out/$split-$route"
        echo "Read $split $route"
        python3 -m catch_bench.cli prepare --commits "$run/commits.jsonl" \
            --probes "$data/probes/$split.parquet" --out "$run/requests.jsonl"
        python3 -m catch_bench.cli answer --requests "$run/requests.jsonl" \
            --executor "$plugin:answer" --out "$run/predictions.jsonl"
    done
done
sha256sum -c "$out/inputs.sha256"
(cd "$out" && sha256sum -c committed.sha256 && sha256sum */predictions.jsonl > frozen.sha256)
# Only the independent scoring processes receive an evaluator file.
for split in source_native fresh; do
    for route in $routes; do
        run="$out/$split-$route"
        echo "Score $split $route"
        python3 -m catch_bench.cli score --predictions "$run/predictions.jsonl" \
            --probes "$data/probes/$split.parquet" --gold "$data/scoring/$split.parquet" \
            --output "$run/report.json" > "$run/summary.json"
    done
done
(cd "$out" && sha256sum -c frozen.sha256)
