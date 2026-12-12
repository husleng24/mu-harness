#!/bin/bash
set -eu
reward=0
if printf '42\n' | cmp -s - /app/value.txt && printf '42\n' | cmp -s - /app/report.txt; then
    reward=1
fi
printf '%s\n' "$reward" > /logs/verifier/reward.txt
