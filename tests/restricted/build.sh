set -eu
b=/scratch/out
mkdir -p /scratch/custom
cat > /scratch/probe.c <<'C'
#define _POSIX_C_SOURCE 200809L
#include "tests/check.h"
#include <unistd.h>
int main(void)
{
    char dir[] = MU_TEST_TMP "/probe-XXXXXX";
    CHECK(mkdtemp(dir));
    CHECK(!rmdir(dir));
    puts(MU_TEST_TMP);
    return 0;
}
C
cc -std=c99 -Werror -Wall -I. '-DMU_TEST_TMP="/scratch/custom"' /scratch/probe.c -o /scratch/custom-probe
test "$(/scratch/custom-probe)" = /scratch/custom
cc -std=c99 -Werror -Wall -I. /scratch/probe.c -o /scratch/default-probe
test "$(/scratch/default-probe)" = /tmp
cmake -S . -B "$b" -DCMAKE_BUILD_TYPE=Release \
  -DMU_BUILD_TUI=ON -DMU_BUILD_STORE=ON -DMU_BUILD_CODEX=ON \
  -DMU_BUILD_ANTHROPIC=ON -DMU_BUILD_KIMI=ON -DMU_BUILD_GLM=ON \
  -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_DOUBAO=ON -DMU_BUILD_GEMINI=ON \
  >/scratch/configure 2>&1 || { tail -20 /scratch/configure >&2; exit 1; }
cmake --build "$b" --parallel 4 >/scratch/compile 2>&1 || { tail -20 /scratch/compile >&2; exit 1; }
"$b/mu" --version | grep -Eq '^mu .+ \(source\)$'
"$b/mu" --help >/scratch/help 2>&1
grep -Fq 'mu run ' /scratch/help
status=0
"$b/mu" update --check >/scratch/update 2>&1 || status=$?
test "$status" = 1
grep -q Rebuild /scratch/update
"$b/mu-minimal" >/scratch/result
printf 'fixture=7 answer=8\nfixture=9 answer=10\n' | cmp - /scratch/result
printf 'verified\n'
