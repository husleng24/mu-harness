#!/bin/bash
# Both executables link the same frozen production libraries.
set -euo pipefail
suite=$(cd "$(dirname "$0")" && pwd)
source=$(cd "$1" && pwd)
out=$(mkdir -p "$2" && cd "$2" && pwd)
mkdir -p "$out/image" "$out/results"
[ "$(git -C "$source" rev-parse HEAD)" = 70ed6021662d4f83ae5a0d65984ee2b4fe3f1eea ]
[ -z "$(git -C "$source" status --porcelain)" ]
python3 -B - "$source/CMakeLists.txt" "$suite" <<'PY'
from pathlib import Path
import sys
path, suite = Path(sys.argv[1]), Path(sys.argv[2])
text = path.read_text()
assert 'add_executable(ac_base' not in text
extra = ''
for arm in ('base', 'candidate'):
    sources = f'"{suite / "bridge.c"}" app/run.c app/agent_provider.c'
    if arm == 'candidate':
        sources += f' "{suite / "bash_only.c"}"'
    extra += f'\nadd_executable(ac_{arm} {sources})\n'
    extra += f'target_link_libraries(ac_{arm} PRIVATE mu_task mu_approval mu_chat mu_store_cli)\n'
    extra += f'target_compile_options(ac_{arm} PRIVATE -Wall -Wextra -Wpedantic)\n'
extra += 'target_link_options(ac_candidate PRIVATE -Wl,--wrap=mu_local_select)\n'
path.write_text(text + extra)
PY
cmake -S "$source" -B "$out/build" -DCMAKE_BUILD_TYPE=Release \
  -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_STORE=ON
cmake --build "$out/build" --parallel 3
ctest --test-dir "$out/build" --output-on-failure --no-tests=error \
  -R '^(mukernel|host|host_boundary|models|projection|chat_gemini|task|run|run_memory|tool_loop|process|jobs|context|read_file|discovery|mutations|changes|approval|decision_coding_tools)$' \
  | tee "$out/results/ctest.txt"
cp "$out/build/ac_base" "$out/image/base"
cp "$out/build/ac_candidate" "$out/image/candidate"
python3 -B - "$suite" "$out/image/cases.json" <<'PY'
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from cases import CASES, fixture
Path(sys.argv[2]).write_text(json.dumps({name: fixture(name) for name in CASES}))
PY
cp "$suite/driver.py" "$suite/Dockerfile" "$out/image/"
sha256sum "$out/image/"{base,candidate,driver.py,cases.json} > "$out/results/build-sha256.txt"
if [ "${AC_NO_DOCKER:-0}" != 1 ]; then
  docker build -t mu-bash-ac:checked "$out/image"
  docker image inspect mu-bash-ac:checked --format '{{.Id}}' > "$out/results/image.txt"
  docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
    mu-bash-ac:checked /bin/bash -c 'rg --version; sed --version; python3 --version' \
    > "$out/results/program-versions.txt"
fi
