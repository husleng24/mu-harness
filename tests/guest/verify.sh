#!/bin/bash
# This file is installed as /job in the fixture. Never run it on a host.
set -euo pipefail
test "$0" = /job && test "$PWD" = /src && test -f /manifest.json || exit 2
mapfile -t options < /suite
suite=${options[0]}
variant=${options[1]}
if [[ $suite = repository* && $EUID = 0 ]]; then
    # Only the trusted test harness may allocate cgroups and tmpfs mounts.
    HOME=/tmp/home python3 -IB -c '
import os
os.setgroups([])
os.setgid(1000)
os.setuid(1000)
os.execl("/usr/bin/setpriv", "setpriv", "--nnp", "/job")'
    args=()
    if [[ $suite = repository-store ]]; then args+=(--store); fi
    bwrap --version
    exec python3 -IB tests/coding/repository.py --disposable-vm /tmp/build/test_repository "${args[@]}"
fi
test "$EUID" = 1000
id
grep -E '^NoNewPrivs:[[:space:]]+1$' /proc/self/status
getconf GNU_LIBC_VERSION
python3 --version
cmake --version
git --version
gcc -dumpfullversion
export TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1
source_check() {
    python3 -IB - <<'PY'
import hashlib, json
from pathlib import Path

expected = Path("/manifest.json").read_bytes()
files = {str(p): [p.lstat().st_mode, p.stat().st_size, hashlib.sha256(p.read_bytes()).hexdigest()]
         for p in Path(".").rglob("*") if p.is_file()}
if files != json.loads(expected):
    raise SystemExit("Source manifest mismatch")
print("SOURCE_VERIFIED", len(files), hashlib.sha256(expected).hexdigest())
PY
}
source_check
b="$TMPDIR/build"
release=(-DCMAKE_BUILD_TYPE=Release -DMU_BUILD_TUI=ON -DMU_BUILD_STORE=ON -DMU_BUILD_CODEX=ON
         -DMU_BUILD_ANTHROPIC=ON -DMU_BUILD_KIMI=ON -DMU_BUILD_GLM=ON -DMU_BUILD_DEEPSEEK=ON
         -DMU_BUILD_DOUBAO=ON -DMU_BUILD_GEMINI=ON)
debug=(-DCMAKE_BUILD_TYPE=Debug -DMU_ENABLE_SANITIZERS=ON)
# The guest driver also tests pinned snapshots from before the env rename.
env_flag=-DMU_BUILD_ENV=ON
env_test=test_env
if [[ -f environment/environment.h ]]; then
    env_flag=-DMU_BUILD_ENVIRONMENT=ON
    env_test=test_environment
fi
flags=()
case "$suite" in
    repository) flags=(-DCMAKE_BUILD_TYPE=Release -DMU_BUILD_TOOLS=ON) ;;
    repository-store) flags=(-DCMAKE_BUILD_TYPE=Release -DMU_BUILD_TOOLS=ON -DMU_BUILD_STORE=ON) ;;
    tools) flags=("${debug[@]}" -DMU_BUILD_TOOLS=ON -DMU_BUILD_STORE=OFF) ;;
    store) flags=("${debug[@]}" -DMU_BUILD_TOOLS=ON -DMU_BUILD_STORE=ON) ;;
    environment) flags=("${debug[@]}" -DMU_BUILD_HOST=OFF "$env_flag") ;;
    release|baseline) flags=("${release[@]}") ;;
    *) exit 2 ;;
esac
echo "CONFIGURE $suite $variant ${flags[*]}"
test ! -e "$b"
cmake -S . -B "$b" "${flags[@]}"
if [[ $suite = repository* ]]; then
    cmake --build "$b" --target test_repository --parallel 4 > /tmp/build.log
    source_check
    exit 0
fi
cmake --build "$b" --parallel 4 >/tmp/build.log
printf 'BUILD_SECONDS=%d\n' "$SECONDS"
du -sb /src "$b" /tmp/home
du --inodes -s /src "$b" /tmp/home
if [[ $suite = release || $suite = baseline ]]; then
    sha256sum "$b"/{mu,mu-minimal}
    "$b/mu" --version | tee /tmp/version
    grep -Eq '^mu .+ \(source\)$' /tmp/version
    "$b/mu" --help > /tmp/help 2>&1
    grep -Fq 'mu run ' /tmp/help
    status=0
    "$b/mu" update --check >/tmp/update 2>&1 || status=$?
    test "$status" = 1
    grep -Fq 'Rebuild' /tmp/update
    echo "CLI source help=0 update=$status"
    "$b/mu-minimal" | tee /tmp/example
    printf 'fixture=7 answer=8\nfixture=9 answer=10\n' | cmp - /tmp/example
    if [[ $variant != clean ]]; then
        head -n1 tests/check.h | grep -Fx '/* Local fixture customization. */'
    fi
    sha256sum tests/check.h
    cat >/tmp/probe.c <<'C'
#define _POSIX_C_SOURCE 200809L
#include "tests/check.h"
#include <unistd.h>
int main(void)
{
    char dir[] = MU_TEST_TMP "/suite-XXXXXX";
    CHECK(mkdtemp(dir));
    CHECK(!rmdir(dir));
    puts(MU_TEST_TMP);
}
C
    cc -std=c99 -Wall -Werror -I. /tmp/probe.c -o /tmp/default
    /tmp/default | grep -x /tmp
    mkdir /tmp/custom
    status=0
    cc -std=c99 -Wall -Werror -I. '-DMU_TEST_TMP="/tmp/custom"' /tmp/probe.c -o /tmp/custom-probe 2>/tmp/diagnostic || status=$?
    if [[ $variant = defect ]]; then
        test "$status" = 1
        grep -E 'tests/check.h:.*error:.*MU_TEST_TMP.*redefined' /tmp/diagnostic
        test ! -e /tmp/custom-probe
        echo 'PROBE default=0 custom=1 reason=redefined'
        source_check
        exit 0
    fi
    test "$status" = 0
    /tmp/custom-probe | grep -x /tmp/custom
    echo 'PROBE default=0 custom=0'
else
    export ASAN_OPTIONS=halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1
    readelf -d "$b/$env_test" >/tmp/linkage
    grep 'NEEDED.*libasan' /tmp/linkage
    grep 'NEEDED.*libubsan' /tmp/linkage
fi
ctest --test-dir "$b" --show-only=json-v1 >/tmp/tests.json
ctest --test-dir "$b" -j2 --output-on-failure --no-tests=error --output-junit /tmp/results.xml
python3 -IB - <<'PY'
from hashlib import sha256
import json
import xml.etree.ElementTree as xml

with open('/tmp/tests.json') as f:
    expected = sorted(row['name'] for row in json.load(f)['tests'])
rows = xml.parse('/tmp/results.xml').findall('testcase')
if not expected or len(expected) != len(set(expected)) or sorted(row.get('name') for row in rows) != expected:
    raise SystemExit("Missing or duplicate CTest result")
if any(row.get('status') != 'run' or any(row.find(tag) is not None for tag in ('skipped','failure','error'))
       for row in rows):
    raise SystemExit("Incomplete CTest run")
print('CTEST_VERIFIED', len(rows), sha256(('\n'.join(expected)+'\n').encode()).hexdigest())
PY
if [[ $suite = baseline ]]; then
    p="$b/decision_peer"
    set -x
    python3 -B benchmarks/decision/environment_pair.py "$p"
    python3 -B benchmarks/decision/long_tasks.py "$p"
    python3 -B benchmarks/decision/long_tasks.py "$p" --store
    python3 -B benchmarks/decision/long_tasks.py "$p" --checkpoint
    python3 -B benchmarks/decision/long_tasks.py "$p" --checkpoint --store
    python3 -B benchmarks/decision/chat_budget.py "$p" benchmarks/live/evidence/long-70/b_tengo.zip --smoke
    bash benchmarks/live/verify.sh
    python3 -B -m unittest discover -s benchmarks/live
    set +x
fi
source_check
echo "SUITE_SECONDS=$SECONDS"
