#!/bin/bash
# Build the exact two runtime snapshots with one identical transport fixture.
set -euo pipefail
suite=$(cd "$(dirname "$0")" && pwd)
base=$(cd "$1" && pwd)
candidate=$(cd "$2" && pwd)
out=$(mkdir -p "$3" && cd "$3" && pwd)
mkdir -p "$out/image" "$out/results"
for arm in base candidate; do
  source=$base
  if [ "$arm" = candidate ]; then source=$candidate; fi
  # Apply the same PTY test synchronization correction to both snapshots.
  # Production runtime sources and all assertions remain unchanged.
  git -C "$source" apply "$suite/pty-wait.patch"
  python3 - "$source/CMakeLists.txt" "$suite/bridge.c" <<'PY'
from pathlib import Path
import sys
path = Path(sys.argv[1])
text = path.read_text()
assert 'add_executable(evolution_peer' not in text
path.write_text(text + '\nadd_executable(evolution_peer "' + sys.argv[2] + '" app/run.c app/agent_provider.c)\n'
                'target_link_libraries(evolution_peer PRIVATE mu_task mu_approval mu_chat mu_store_cli)\n')
PY
  cmake -S "$source" -B "$out/$arm" -DCMAKE_BUILD_TYPE=Release \
    -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_STORE=ON -DMU_BUILD_TUI=ON
  cmake --build "$out/$arm" --parallel 3
  ctest --test-dir "$out/$arm" --output-on-failure \
    -R '^(mukernel|host|host_boundary|models|projection|chat_gemini|task|run|run_memory|run_describe|tool_loop|tui_setup|tui_entry|tui_login|repair_baseline(_chat)?)$' \
    | tee "$out/results/$arm-ctest.txt"
  python3 -B "$suite/pty_probe.py" "$out/$arm/mu" "$out/$arm/test_tui_login" "$source/tests" \
    | tee "$out/results/$arm-pty-fragment.txt"
  cp "$out/$arm/evolution_peer" "$out/image/$arm"
done
python3 -B - "$suite" "$out/image/cases.json" <<'PY'
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from cases import CASES, fixture
Path(sys.argv[2]).write_text(json.dumps({name: fixture(name) for name in CASES}))
PY
cp "$suite/driver.py" "$suite/Dockerfile" "$out/image/"
# Only public fixtures and the secret-free driver enter the agent image.
# The solution and independent verifier modules stay on the controller.
sha256sum "$out/image/base" "$out/image/candidate" "$out/image/driver.py" "$out/image/cases.json" \
  > "$out/results/build-sha256.txt"
docker build -t mu-evolution:checked "$out/image"
docker image inspect mu-evolution:checked --format '{{.Id}}' > "$out/results/image.txt"
