"""Probe one-shot and interactive budgets from a disposable checkout, offline."""
from pathlib import Path
import subprocess
import tempfile


PROBE = r'''
#include "options.h"
#include <string.h>

int main(int argc, char **argv)
{
    int mode = argv[1][0], ok;
    mu_run_options_t run = mu_run_options_defaults();
    mu_task_start_t start = {.session=27};
    unsigned char before[sizeof(run)], selection[sizeof(start)];
    run.task.steps = 31;
    run.task.requests = 17;
    memcpy(before, &run, sizeof(run));
    memcpy(selection, &start, sizeof(start));
    argc -= 2;
    argv += 2;
    if (mode == 'r') ok = mu_task_options_parse(argc, argv, &run);
    else if (mode == 'd') ok = mu_task_options_restricted(argc, argv, &run, 0);
    else if (mode == 's') ok = mu_task_options_start(argc, argv, &run.task, &start);
    else ok = mu_task_options_overlay(argc, argv, &run.task);
    if (!ok) return memcmp(before, &run, sizeof(run)) ||
        memcmp(selection, &start, sizeof(start)) ? 3 : 2;
    return run.task.steps == 2 && run.task.requests == 5 && run.task.text &&
        !strcmp(run.task.text, "--steps") ? 0 : 1;
}
'''


def main(root):
    build = root / 'build'
    (root / 'probe.c').write_text(PROBE)
    (root / 'CMakeLists.txt').write_text('''cmake_minimum_required(VERSION 3.16)
project(daily C)
add_subdirectory("${TREE}" upstream)
add_executable(probe probe.c)
target_link_libraries(probe PRIVATE mu_options)
''')
    subprocess.run(['cmake', '-S', root, '-B', build, '-DTREE=' + str(Path.cwd()),
                    '-DMU_BUILD_TOOLS=ON'], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(['cmake', '--build', build, '--parallel', '2', '--target', 'probe'],
                   check=True, stdout=subprocess.DEVNULL)
    failures = []
    for mode in ('run', 'deployment', 'start', 'overlay'):
        for extra in ([], ['--steps', '100'], ['--steps', '2'],
                      ['--requests', '1'], ['--requests', '5']):
            args = ['--steps', '2', '--requests', '5', '--model', 'offline', '--allow-read',
                    '--workspace', '/workspace', *extra, '--', '--steps']
            code = subprocess.run([build / 'probe', mode, *args], timeout=10).returncode
            if code != (2 if extra else 0):
                failures.append((mode, extra, code))
    if failures:
        raise SystemExit(f'Budget cases failed (0/1 accepted, 2 rejected, 3 modified on rejection): {failures}')
    print('A1 passed: 20 budget cases')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as scratch:
        main(Path(scratch))
