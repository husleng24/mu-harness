#ifndef MU_TEST_BASH_FIXTURE_H
#define MU_TEST_BASH_FIXTURE_H

#include "check.h"
#include "shared/json.h"
#include <errno.h>
#include <stdlib.h>
#include <string.h>

/* A command missing inside Bash returns 127. Test a missing interpreter
 * independently, and check the exact environment before Bash adds its own
 * variables. Only async-signal-safe operations belong in this child. */
static int missing_bash;
int __real_execve(const char *, char *const [], char *const []);
int __wrap_execve(const char *path, char *const argv[], char *const envp[])
{
    if (!strcmp(path, "/bin/bash")) {
        if (missing_bash) { errno = ENOENT; return -1; }
        if (!envp[0] || strcmp(envp[0], "PATH=/usr/bin:/bin") ||
            !envp[1] || strcmp(envp[1], "LANG=C") || !envp[2] ||
            strcmp(envp[2], "LC_ALL=C") || envp[3]) { errno = EINVAL; return -1; }
    }
    return __real_execve(path, argv, envp);
}

/* The fixture and compiler may have arbitrary build paths. Single-quote
 * every argument. exec makes the fixture the process group leader. */
static char *fixture_command(const char *cwd, const char *const *argv)
{
    char script[8192] = "exec", *result;
    size_t i, used = 4;
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *root;
    for (i = 0; argv[i]; ++i) {
        const char *p = argv[i];
        CHECK(used + 4 <= sizeof(script));
        script[used++] = ' ';
        script[used++] = '\'';
        for (; *p; ++p) {
            CHECK(used + 6 <= sizeof(script));
            if (*p == '\'') { memcpy(script+used, "'\\''", 4); used += 4; }
            else script[used++] = *p;
        }
        script[used++] = '\'';
    }
    script[used] = 0;
    CHECK(doc && (root = yyjson_mut_obj(doc)) != NULL);
    yyjson_mut_doc_set_root(doc, root);
    CHECK(yyjson_mut_obj_add_str(doc, root, "cwd", cwd) && yyjson_mut_obj_add_str(doc, root, "command", script));
    result = yyjson_mut_write(doc, 0, NULL);
    CHECK(result != NULL);
    yyjson_mut_doc_free(doc);
    return result;
}
#endif
