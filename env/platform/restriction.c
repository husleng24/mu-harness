#define _POSIX_C_SOURCE 200809L
#include "internal.h"
#include <stdio.h>
#include <string.h>
#include <unistd.h>

int mu_restricted_available(void)
{
#ifdef __APPLE__
    return !access("/usr/bin/sandbox-exec", X_OK) && !access("/bin/bash", X_OK);
#else
    return 0;
#endif
}
/* Supply distinct parameters to the kernel profile. Never interpolate a
 * workspace path in shell source or grant the containing directory writes. */
int mu_restriction_init(mu_restriction_t *r, const char *root, const char *output)
{
    int n;
    n = snprintf(r->read_rule, sizeof(r->read_rule), "ROOT=%s", root);
    if (n < 0 || (size_t)n >= sizeof(r->read_rule)) return 0;
    n = snprintf(r->write_rule, sizeof(r->write_rule), "OUT=%s/%s", root, output);
    if (n < 0 || (size_t)n >= sizeof(r->write_rule)) return 0;
    return 1;
}

int mu_restricted_command(const mu_restriction_t *c, char **argv, size_t capacity)
{
    /* Only the trusted bootstrap sees the unrestricted environment (already
     * stripped of inherited data and descriptors). The reviewed script stays
     * a separate argument until sandbox-exec installs the kernel profile.
     * No fork: the single process budget covers Bash and any exec successor.
     * dyld needs the root directory itself, not its subtree. */
    static const char profile[] =
        "(version 1)(deny default)"
        "(allow file-read* (literal \"/\") (literal \"/dev/null\") (subpath (param \"ROOT\")))"
        "(allow file-read* file-map-executable process-exec (literal \"/bin/bash\")"
        " (literal \"/bin/cat\") (literal \"/usr/bin/awk\"))"
        "(allow file-write-create file-write-data (literal (param \"OUT\")))";
    char *prefix[] = {"/bin/bash", "--noprofile", "--norc", "-c",
        "umask 077 && ulimit -c 0 && ulimit -n 64 && ulimit -t 5 && ulimit -f 256 && exec \"$@\"",
        "mu-limit", "/usr/bin/sandbox-exec", "-D", (char *)c->read_rule, "-D", (char *)c->write_rule,
        "-p", (char *)profile};
    size_t count = 0, n = sizeof(prefix) / sizeof(*prefix);
    while (count < capacity && argv[count]) ++count;
    if (count == capacity || n >= capacity - count || !mu_restricted_available()) return 1;
    memmove(argv + n, argv, (count + 1) * sizeof(*argv));
    memcpy(argv, prefix, sizeof(prefix));
    return 0;
}
