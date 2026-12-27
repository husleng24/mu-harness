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
    'dns': r'ENOTFOUND|EAI_AGAIN|getaddrinfo',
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
LOGS = ('run.log', 'test-stdout.txt', 'base_run.log', 'new_run.log', 'ctrf_convert.log',
        'base.xml', 'new.xml', 'reports/base.xml', 'reports/new.xml',
        'reports/base-ctrf.json', 'reports/new-ctrf.json', 'ctrf.json')


def counts(data):
    if len(data) > CAP:
        return {'oversized': True}
    text = data.decode(errors='replace')
    return {'bytes': len(data), **{k: n for k, pattern in SIGNS.items()
                                  if (n := sum(1 for _ in re.finditer(pattern, text, re.I)))}}


def inspect(root, stream):
    results = {'verifier': counts(stream.read(CAP+1))}
    for name in LOGS:
        path = root/name
        if not path.parent.is_symlink() and not path.is_symlink() and path.is_file():
            with path.open('rb') as log:
                results[name] = counts(log.read(CAP+1))
    return results


if __name__ == '__main__':
    print('SIGNALS', json.dumps(inspect(Path('/logs/verifier'), sys.stdin.buffer), sort_keys=True))
