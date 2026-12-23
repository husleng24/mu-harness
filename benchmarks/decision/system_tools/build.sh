#!/bin/bash
set -euo pipefail
study=benchmarks/decision/system_tools
out="$PWD/build/system-tools"
mkdir -p "$out"
for arm in base lean; do
    mkdir "$out/$arm-source"
    git archive HEAD | tar -x -C "$out/$arm-source"
    touch "$out/$arm-source/.system-tools-export"
    if [[ "$arm" == lean ]]; then python3 -B "$study/candidate.py" "$out/$arm-source"; fi
    cmake -S "$out/$arm-source" -B "$out/$arm-build" -DCMAKE_BUILD_TYPE=Release \
        -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_MEMORY=ON
    if [[ "$arm" == base ]]; then
        cmake --build "$out/$arm-build" --parallel 3
        ctest --test-dir "$out/$arm-build" --output-on-failure
    else
        cmake --build "$out/$arm-build" --parallel 3 --target decision_peer test_rules test_task test_process_text
        ctest --test-dir "$out/$arm-build" --output-on-failure -R '^(rules|task|process_text)$'
    fi
    cp "$out/$arm-build/decision_peer" "$out/$arm"
done
python3 -B -m unittest discover -s "$study" -p 'test_*.py'
python3 -B "$study/check_transport.py" "$out/base" "$out/lean"
mkdir -p "$out/image/modules/study"
cp "$out/base" "$out/lean" "$out/image/"
cp "$study/Dockerfile" "$out/image/"
cp "$study/worker.py" "$out/image/modules/study/"
cp benchmarks/decision/{terminal,agent,paired,reader,history}.py "$out/image/modules/"
sha256sum "$out/base" "$out/lean"
docker build -t mu-system-tools:132 "$out/image"
python3 -B "$study/run.py" preflight preflight.jsonl
python3 -B "$study/report.py" preflight.jsonl --preflight
