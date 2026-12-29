#!/usr/bin/env bash
# Trusted offline Linux copies only. Relink the two existing mu binaries
# against the same test_http curl hooks, with synthetic CLI input on a PTY.
set -euo pipefail
test "$(id -u)" != 0
test -f build/base/CMakeFiles/mu.dir/link.txt
test -f build/new/CMakeFiles/mu.dir/link.txt
ulimit -c 0
python3 -IBS - <<'PY'
from pathlib import Path
s=Path('tests/test_http.c').read_text()
p=s[:s.index('CURLcode __wrap_curl_easy_perform')].replace('else CHECK(strcmp(body, "{}") == 0);','else CHECK(printf("request %s\\n",body) > 0 && !fflush(stdout));')
e=s[s.index('CURLcode __wrap_curl_easy_getinfo'):s.index('static int cancelled')]
Path('build/offline.c').write_text(p+e+r'''
CURLcode __wrap_curl_easy_perform(CURL *curl)
{
    char raw[4096];
    size_t n;
    (void)curl;
    CHECK(spy.auth && spy.peer && spy.host && spy.redirects && spy.version);
    CHECK(!strcmp(spy.url,"https://api.deepseek.com/chat/completions"));
    spy.status = 0;
    if (!fgets(raw, sizeof(raw), stdin)) return CURLE_RECV_ERROR;
    n = strlen(raw);
    CHECK(n > 0 && raw[n-1] == '\n' && spy.write(raw,1,n,spy.write_data) == n);
    spy.status = !strcmp(raw,"!fault 500\n") || !strcmp(raw,"!fault incomplete_500\n") ? 500 : 200;
    return !strcmp(raw,"!fault incomplete_500\n") ? CURLE_PARTIAL_FILE : CURLE_OK;
}
''')
PY
for b in base new; do (
cd build/$b
source <(sed -n 's/^\(C_[A-Z]*\) = \(.*\)$/\1="\2"/p' CMakeFiles/test_http.dir/flags.make)
cc $C_DEFINES $C_INCLUDES $C_FLAGS -I../../tests -c ../offline.c -o offline.o
sed 's@-o mu @offline.o -Wl,--wrap=curl_easy_perform,--wrap=curl_easy_setopt,--wrap=curl_easy_getinfo -o offline @' CMakeFiles/mu.dir/link.txt | bash -e
nm offline | grep ' T __wrap_curl_easy_perform' >/dev/null
if nm -u offline | grep ' curl_easy_perform'; then exit 1; fi
); done
cd benchmarks/decision
env -i PATH="$PATH" HOME=/nonexistent MU_DEEPSEEK_API_KEY=synthetic-key python3 -BS - <<'PY'
from pathlib import Path
import test_continuity as t
for version in ('base','new'):
 t.PEER=Path('../../build',version,'offline').resolve()
 for fault in ('eof','500','incomplete_500'):
  c=t.Continuity()
  try:
   c.project()
   r=c.session(fault)
   assert r['exit']==1 and len(r['reviews'])==1 and len(r['trace'])==3
   log=r['diagnostic']
   code=[x for x in log.splitlines() if x.startswith('model_interruption')]
   assert 'private' not in log + r['answer']
   print(version, fault, *code or ['no interruption metadata'])
   if version=='base':
    assert not code
   elif fault=='500':
    assert 'status=500' in code[0] and 'next=review' in code[0]
    c.rebuild(c.session(handoff=True, requests=6))
    print('handoff: fresh check, original count and reconstruction verified')
   else:
    assert 'next=stop' in code[0]
    if fault == 'incomplete_500':
     assert 'stage=incomplete http=attempted status=500' in code[0]
  finally:
   c.doCleanups()
PY
