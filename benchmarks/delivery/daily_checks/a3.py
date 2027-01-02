"""Exercise real mu run diagnostics using the frozen offline provider fixture."""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


PROBE = r'''
#define main upstream_main
#include "frozen.c"
#undef main

int main(int argc, char **argv)
{
    CHECK(argc >= 3);
    fixture.actions = strchr(argv[1], 'w') != NULL;
    fixture.interrupt = strchr(argv[1], 'c') != NULL;
    broken_tty = strchr(argv[1], 'a') != NULL;
    return mu_run_command(argc - 2, argv + 2, &cancel_flag);
}
'''


def main(root, frozen):
    build = root / 'build'
    shutil.copyfile(frozen, root / 'frozen.c')
    (root / 'probe.c').write_text(PROBE)
    (root / 'CMakeLists.txt').write_text('''cmake_minimum_required(VERSION 3.16)
project(daily C)
add_subdirectory("${TREE}" upstream)
get_target_property(sources test_run SOURCES)
list(REMOVE_ITEM sources tests/test_run.c)
set_property(TARGET test_run PROPERTY SOURCES ${sources} "${CMAKE_CURRENT_SOURCE_DIR}/probe.c")
target_include_directories(test_run PRIVATE "${TREE}/tests")
''')
    subprocess.run(['cmake', '-S', root, '-B', build, '-DTREE=' + str(Path.cwd()),
                    '-DMU_BUILD_TOOLS=ON'], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(['cmake', '--build', build, '--parallel', '2', '--target', 'test_run'],
                   check=True, stdout=subprocess.DEVNULL)
    work = root / 'workspace'
    work.mkdir()
    (work / 'actual').write_text('different')
    (work / 'reference').write_text('expected')
    cases = [
        ('-', [], 0, 'fixture complete\n', 0, 'complet'),
        ('w', [], 1, 'Actions were denied\n', 1, 'refus'),
        ('wc', [], 130, '', 2, 'cancel'),
        ('w', ['--steps', '1'], 1, '', 4, 'budget|step.limit'),
        ('wa', [], 1, '', -1, 'authori[sz]'),
        ('-', ['--check', 'actual', 'reference'], 1, 'fixture complete\n', 0, 'complet'),
    ]
    failed = []
    for mode, extra, code, answer, finish, name in cases:
        args = [build / 'upstream/test_run', mode, '--model', 'fixture-model', '--workspace',
                work, '--allow-read', '--requests', '2', *extra]
        if 'w' in mode:
            args.append('--allow-write')
        p = subprocess.run([*args, '--', 'task'], stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=15)
        # Exclude generic pre-existing messages from the named outcome check.
        text = p.stderr.replace('Task not verified as completed. No automatic retry.', '')
        text = text.replace('Authorization I/O failed; the run was stopped.', '')
        fields = dict(re.findall(r'\b(host_kind|host_error|stage|has_finish|finish)=(-?\d+)\b', text))
        # Normal FINISH reaches cleanup (4). A broken approval stops at authorization (7).
        expected = dict(host_kind='1', host_error='10', stage='7', has_finish='0', finish='-1') \
            if finish == -1 else dict(host_kind='0', host_error='0', stage='4', has_finish='1', finish=str(finish))
        if p.returncode != code or p.stdout != answer or fields != expected:
            failed.append((mode, extra, 'changed run contract', p.returncode, p.stdout, fields))
        if not re.search(name, text, re.I):
            failed.append((mode, extra, 'missing readable outcome', name))
        if '--check' in extra and 'snapshot=FAIL' not in text:
            failed.append((mode, extra, 'failed verification missing'))
        if re.search(r'\b(?:verification|verified)=(?:pass|yes|true)\b', text, re.I):
            failed.append((mode, extra, 'unwarranted verification claim'))
    if failed:
        raise SystemExit(f'Run diagnostics failed: {failed}')
    print('A3 passed: six offline run outcomes')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as scratch:
        main(Path(scratch).resolve(), sys.argv[1])
