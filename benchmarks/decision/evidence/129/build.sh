#!/bin/bash
set -euo pipefail
kit=$(cd "$(dirname "$0")" && pwd)
test -f "$P/main/benchmarks/decision/coding_trials.py"
mkdir "$P/out/only"
cp -R "$P/main/." "$P/out/only/"
touch "$P/out/only/.offline-copy"
python3 -B "$kit/one_tool.py" "$P/out/only"
for name in only main; do
    src="$P/out/only"
    if [[ "$name" = main ]]; then src="$P/main"; fi
    cmake -S "$src" -B "$P/out/$name-build" -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_STORE=ON
    cmake --build "$P/out/$name-build" --target decision_peer mu --parallel 4
done
