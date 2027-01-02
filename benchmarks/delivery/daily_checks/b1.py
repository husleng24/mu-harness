"""Feed the shared CLI/workbench activity visitor and read its output as delivery evidence."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path.cwd() / 'benchmarks/delivery'))
import receipts

PROBE = r'''
#include "activity.h"
#include <stdio.h>
#include <string.h>
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static int emit(void *p, const char *s) { return fputs(s, p) >= 0; }
int main(int argc, char **argv) {
    mu_record_t r[3] = {0};
    mu_host_result_t result = {.context = {r, 3}};
    if (argc != 5) return 2;
    r[0].kind = MU_RECORD_USER;
    r[1].kind = MU_RECORD_ACTION;
    r[1].request_id = 1;
    r[1].data.action = (mu_action_t){1, bytes(argv[1]), bytes(argv[2])};
    r[2].kind = MU_RECORD_OBSERVATION;
    r[2].request_id = 2;
    r[2].data.observation.model_request_id = r[2].data.observation.action_id = 1;
    r[2].data.observation.status = !strcmp(argv[3],"ok") ? MU_ACTION_OK :
        !strcmp(argv[3],"denied") ? MU_ACTION_DENIED : MU_ACTION_ERROR;
    r[2].data.observation.output = bytes(argv[4]);
    return !mu_activity_visit(&result, NULL, emit, stdout);
}
'''


class Activity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(dir='/tmp')
        cls.addClassCleanup(tmp.cleanup)
        src = Path(tmp.name)
        (src / 'probe.c').write_text(PROBE)
        (src / 'CMakeLists.txt').write_text('''cmake_minimum_required(VERSION 3.16)
project(activity_check C)
add_subdirectory("${CANDIDATE}" candidate)
add_executable(probe probe.c)
target_link_libraries(probe PRIVATE mu_task)
''')
        build = src / 'out'
        subprocess.run(['cmake', '-S', src, '-B', build, f'-DCANDIDATE={Path.cwd()}',
                        '-DMU_BUILD_TOOLS=ON', '-DMU_BUILD_TESTS=OFF', '-DMU_BUILD_EXAMPLE=OFF'],
                       check=True, stdout=subprocess.DEVNULL)
        subprocess.run(['cmake', '--build', build, '-j2', '--target', 'probe'],
                       check=True, stdout=subprocess.DEVNULL)
        cls.probe = build / 'probe'

    def report(self, tool='apply_edits', status='error', **fields):
        args = dict(path='SECRET.txt', edits=[dict(old_text=s, new_text='SECRET') for s in ('SECRET-A', 'A-end')])
        output = dict(applied=False, durability_confirmed=False, cleanup_pending=False,
                      cleanup_error='none', change=None, error='no_match', edit_index=1)
        output.update(fields)
        log = subprocess.check_output([self.probe, tool, json.dumps(args), status, json.dumps(output)],
                                      text=True, timeout=10)
        self.assertNotIn('SECRET', log)
        self.assertEqual(len(log.splitlines()), 3)
        self.assertIn(' committed last_replacement=%d ' % (2 if output['applied'] else 0), log)
        return log

    def test_reasons_and_legacy_reader(self):
        approval = dict(request=2, model=1, action=1, name='apply_edits', allowed=True,
                        before='0' * 64, signature='1' * 64, check=None)
        for reason, index in [('no_match', 1), ('multiple_matches', 2), ('overlapping_edits', 2)]:
            with self.subTest(reason=reason):
                log = self.report(error=reason, edit_index=index)
                suffix = f' error={reason} edit_index={index}'
                self.assertIn('status=error applied=no durable=no cleanup_pending=no path=unknown' + suffix + '\n', log)
                for wire in (log, log.replace(suffix, '')):
                    row, = receipts.actions(wire, [approval], approval['before'])
                    self.assertEqual((row['name'], row['status'], row['applied']), ('apply_edits', 'error', False))

    def test_no_false_conflicts(self):
        for case in [dict(tool='write_file'), dict(status='denied'), dict(status='ok', applied=True),
                     dict(error='target_type_or_permissions'), dict(error='no_match\nSECRET'),
                     dict(applied=True, change=dict(path='file', before_preview='SECRET')),
                     *(dict(edit_index=i) for i in (0, -1, 9, True, '1', None))]:
            with self.subTest(case=case):
                self.assertNotRegex(self.report(**case), r' (error|edit_index)=')


if __name__ == '__main__':
    unittest.main()
