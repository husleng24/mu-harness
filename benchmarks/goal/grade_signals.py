"""Unprivileged, read-only guest diagnostics. Only fixed categories and bounded counts leave the guest."""
import json
from pathlib import Path
import re
import sys

CAP = 8*1024*1024
SIGNS = {
    'access': r'EACCES|permission denied|operation not permitted|EPERM',
    'files': r'EMFILE|ENFILE|too many open files',
    'space': r'ENOSPC|no space left',
    'memory': r'ENOMEM|heap out of memory|SIGKILL|allocation failed',
    'process': r'EAGAIN|pthread_create|resource temporarily unavailable|cannot fork',
    'missing': r'ENOENT|no such file|not found',
    'module': r'cannot find (?:module|package)|MODULE_NOT_FOUND|failed to load|cannot resolve',
    'binding': r'native binding|shared object file|ERR_DLOPEN_FAILED',
    'offline': r'ENOTCACHED|only-if-cached|network is unreachable|ENETUNREACH',
    'dns': r'ENOTFOUND|EAI_AGAIN|getaddrinfo|no such host|temporary failure in name resolution',
    'go_dependency': r'missing go.sum entry|no required module|module lookup disabled|cannot find package|go: downloading',
    'go_build': r'build failed|compile error|cannot use .{1,128} as |undefined: |too many arguments|not enough arguments',
    'go_undefined': r'\bundefined: ',
    'go_receiver': r'has no field or method|unknown field|does not implement',
    'go_type': r'cannot use .{1,128} as |cannot convert|invalid operation|mismatched types',
    'go_signature': r'not enough arguments|too many arguments|assignment mismatch|return values',
    'go_version': r'requires go1\.|requires go >=|requires newer go|built with go|language version',
    'go_duplicate': r'redeclared|already declared|duplicate method|duplicate field',
    'go_unused': r'imported and not used|declared and not used',
    'go_import': r'is not in std|cannot find module|no Go files|import cycle|build constraints',
    'go_failed_build': r'build failed',
    'go_syntax': r'syntax error|missing return|missing comma|expected operand',
    'go_vendor': r'inconsistent vendoring|/vendor/|/pkg/mod/',
    'go_cgo': r'\bcgo\b|gcc:|linker command failed',
    'go_run': r'=== RUN\s+',
    'go_skipped': r'--- SKIP:',
    'go_failed': r'--- FAIL:',
    'go_passed': r'--- PASS:',
    'go_timer': r'test timed out|deadline exceeded|context canceled',
    'go_process': r'newosproc|failed to create new OS thread|signal: killed|runtime: out of memory',
    'panic': r'\bpanic:|fatal error:',
    'address': r'address already in use|cannot assign requested address|bind:|dial tcp|listen tcp',
    'cert': r'x509:|unknown authority|certificate has expired',
    'timestamp': r'local time|time zone|timezone|timestamp|invalid date|unknown time zone',
    'expected': r'expected\b|\bwant\b|not equal|mismatch|\bgot\b',
    'nil': r'nil pointer|invalid memory address',
    'dir': r'not a directory|is a directory|directory not empty|read-only file system',
    'git_apply': r'patch failed|patch does not apply|corrupt patch',
    'toolchain': r'command not found|executable file not found|exec format error',
    'device': r'/dev/urandom|/dev/null|/dev/tty|inappropriate ioctl',
    'user': r'unknown user|user: lookup|unknown userid',
    'unsupported': r'not implemented|not supported|unsupported',
    'env': r'not set|environment variable|missing environment',
    'service': r'ECONNREFUSED|connection refused|ECONNRESET',
    'timeout': r'timed? ?out|ETIMEDOUT|exceeded time',
    'node': r'node:internal|node:events|npm err',
    'config': r'failed to load config|startup error|configuration error',
    'tests_absent': r'no test (?:files|suite)|no tests found|no tests collected',
    'runtime': r'TypeError|ReferenceError|SyntaxError|RangeError',
    'assertion': r'AssertionError|expect\(',
    'home': r'/root/|/home/',
    'loopback': r'localhost|127\.0\.0\.1|::1',
    'proc': r'/proc/|/dev/(?:fd|std|shm)',
    'git': r'fatal:|dubious ownership',
    'limit': r'ERR_OUT_OF_RANGE|out of range|exceeded maximum',
    'report': r'no test results|invalid xml|parse error|no such report',
    'finished': r'test files|tests passed|tests failed',
}
STREAMS = ('go-1.stream', 'go-2.stream')
LOGS = (*STREAMS, 'run.log', 'test-stdout.txt', 'base_run.log', 'new_run.log', 'ctrf_convert.log',
        'base.xml', 'new.xml', 'reports/base.xml', 'reports/new.xml',
        'reports/base-ctrf.json', 'reports/new-ctrf.json', 'ctrf.json')


# Match compiler positions only against the local reference. Never read
# paths mentioned by a diagnostic or return a line number or identifier.
LOCATIONS = {'go_added_line', 'go_existing_line', 'go_test_line', 'go_other_line', 'go_added_symbol',
             'go_qualified', 'go_undefined_local', 'go_undefined_exported'}
_POSITION = re.compile(r'(?<![a-zA-Z0-9_./-])([a-zA-Z0-9_./-]{1,512}\.go):([0-9]{1,9}):[0-9]{1,9}: (.{1,180})')


def additions(data):
    files, names = {}, set()
    path = line = None
    for raw in data.decode(errors='replace').splitlines():
        if raw.startswith('diff --git '):
            path = line = None
        elif raw.startswith('+++ b/') and line is None:
            path = raw[6:].split('/')[-1]
            files.setdefault(path, set())
        elif path and (header := re.match(r'@@ -[0-9,]+ \+([0-9]{1,9})[0-9,]* @@', raw)):
            line = int(header[1])
        elif path and line and raw.startswith(('+', ' ')):
            if raw.startswith('+'):
                files[path].add(line)
                if found := re.match(r'\+(?:func|type|var|const) (\w+)', raw):
                    names.add(found[1])
            line += 1
    return files, names


def locations(text, source):
    files, names = source
    items = {}
    def count(tag):
        items[tag] = items.get(tag, 0)+1
    for hit in _POSITION.finditer(text):
        leaf = hit[1].split('/')[-1]
        if leaf in files:
            count('go_added_line' if int(hit[2]) in files[leaf] else 'go_existing_line')
        else:
            count('go_test_line' if leaf.endswith('_test.go') else 'go_other_line')
        if missing := re.match(r'undefined: ([\w.]+)', hit[3]):
            key = missing[1]
            if key in names:
                count('go_added_symbol')
            if '.' in key:
                count('go_qualified')
            else:
                count('go_undefined_exported' if key[0].isupper() else 'go_undefined_local')
    return items


def counts(data, source=None):
    if len(data) > CAP:
        return {'oversized': True}
    text = data.decode(errors='replace')
    return {'bytes': len(data), **(locations(text, source) if source else {}),
            **{k: n for k, pattern in SIGNS.items()
               if (n := sum(1 for _ in re.finditer(pattern, text, re.I)))}}


def inspect(root, stream, source=None, *, streams=None):
    results = {'verifier': counts(stream.read(CAP+1), source)}
    for name in LOGS:
        path = root/name
        if name in STREAMS:
            options = [path, root/'reports'/name]
            if streams is not None:
                options.append(streams/name)
            if any(f.parent.is_symlink() or f.is_symlink() for f in options):
                raise ValueError('linked diagnostic stream')
            found = [f for f in options if f.exists()]
            if not found:
                continue
            path, = found
        if not path.parent.is_symlink() and not path.is_symlink() and path.is_file():
            with path.open('rb') as log:
                results[name] = counts(log.read(CAP+1), source)
    return results


def capture(reader, writer, copy):
    """Forward the entire diagnostic stream, retaining at most one overflow byte."""
    remaining = CAP+1
    while chunk := reader.read1(65536):
        if writer.write(chunk) != len(chunk):
            raise OSError('incomplete diagnostic relay')
        writer.flush()
        if remaining:
            part = chunk[:remaining]
            if copy.write(part) != len(part):
                raise OSError('incomplete diagnostic copy')
            remaining -= len(part)


if __name__ == '__main__':
    streams = Path('/tmp/grade-streams')
    if len(sys.argv) == 2 and sys.argv[1] in ('1', '2'):
        path = streams/STREAMS[int(sys.argv[1])-1]
        with path.open('xb') as output:
            capture(sys.stdin.buffer, sys.stdout.buffer, output)
        sys.exit(0)
    reference = Path('/tests/reference.patch')
    source = None
    if reference.exists():
        if reference.is_symlink() or not reference.is_file() or reference.stat().st_size > CAP:
            raise ValueError('invalid reference')
        with reference.open('rb') as stream:
            source = additions(stream.read(CAP))
    print('SIGNALS', json.dumps(inspect(Path('/logs/verifier'), sys.stdin.buffer, source, streams=streams), sort_keys=True))
