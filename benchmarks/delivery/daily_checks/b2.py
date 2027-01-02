"""Capture mu run's final answer on a raw terminal using an offline model."""
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import tty


def build_probe(root, frozen):
    fixture = frozen.read_text().replace('"fixture complete"', 'fixture_reply')
    (root / 'probe.c').write_text('#define main upstream_main\nstatic const char *fixture_reply;\n' +
                                  fixture + '''
#undef main
int main(int argc, char **argv)
{
    CHECK(argc == 3);
    fixture_reply = argv[2];
    return run(argv[1], 0, 0, 0);
}
''')
    (root / 'CMakeLists.txt').write_text('''cmake_minimum_required(VERSION 3.16)
project(daily C)
add_subdirectory("${TREE}" upstream)
get_target_property(sources test_run SOURCES)
list(REMOVE_ITEM sources tests/test_run.c)
set_property(TARGET test_run PROPERTY SOURCES ${sources} "${CMAKE_CURRENT_SOURCE_DIR}/probe.c")
target_include_directories(test_run PRIVATE "${TREE}/tests")
''')
    build = root / 'build'
    subprocess.run(['cmake', '-S', root, '-B', build, '-DTREE=' + str(Path.cwd()),
                    '-DMU_BUILD_TOOLS=ON'], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(['cmake', '--build', build, '--parallel', '2', '--target', 'test_run'],
                   check=True, stdout=subprocess.DEVNULL)
    return build / 'upstream/test_run'


def answer(probe, work, text):
    master, slave = os.openpty()
    try:
        tty.setraw(slave)
        subprocess.run([probe, work, text.encode()], stdin=subprocess.DEVNULL, stdout=slave,
                       stderr=subprocess.PIPE, check=True, timeout=15)
        data = bytearray()
        while select.select([master], [], [], 0 if data else 1)[0]:
            data.extend(os.read(master, 4096))
        return data.decode()
    finally:
        os.close(slave)
        os.close(master)


def main(root, frozen):
    probe = build_probe(root, frozen)
    work = root / 'workspace'
    work.mkdir()
    plain = '文件\tcafé — Ελληνικά שלום العربية 🚀\nreport'
    if answer(probe, work, plain) != plain + '\n':
        raise SystemExit('Ordinary Unicode, tab or line break changed')
    prefix, suffix = plain + '-', 'txt.exe\n'
    failed = []
    for point in (*range(0x202A, 0x202F), *range(0x2066, 0x206A), 7, 13, 27, 127):
        out = answer(probe, work, prefix + chr(point) + suffix[:-1])
        marker = out[len(prefix):-len(suffix)]
        if not (out.startswith(prefix) and out.endswith(suffix) and marker.strip() and marker.isprintable()):
            failed.append(f'U+{point:04X}')
    if failed:
        raise SystemExit(f'Expected a visible marker between unchanged filename parts: {failed}')
    print('B2 passed: Unicode text, nine direction controls and four terminal controls')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(dir='/tmp') as scratch:
        main(Path(scratch).resolve(), Path(sys.argv[1]))
