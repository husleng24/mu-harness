#define _POSIX_C_SOURCE 200809L
#include "../check.h"
#include "repository.h"
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* No model, Host, action adapter, launcher or privileged fixture. */
int main(void)
{
    char root[] = MU_TEST_TMP "/mu-guard-XXXXXX", work[512], scratch[512];
    struct stat st;
    mu_workspace_id_t id;
    mu_cancel_t cancel = {0};
    const char *reason;
    FILE *f;
    CHECK(mkdtemp(root) && !chdir(root) && !stat(".", &st));
    id = (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino};
    CHECK(!mkdir("work", 0700) && !mkdir("scratch", 0700));
    CHECK(snprintf(work, sizeof(work), "%s/work", root) > 0 &&
          snprintf(scratch, sizeof(scratch), "%s/scratch", root) > 0);
    CHECK(!mu_runtime_open(work, scratch, root, 0, &reason) && reason &&
          strstr(reason, "no unrestricted fallback"));
    CHECK(mu_repository_reconcile(root, &id, "out", "approved", &cancel) && access("out", F_OK));
    f = fopen("out", "wb");
    CHECK(f && fputs("approved", f) >= 0 && !fclose(f));
    CHECK(!mu_repository_reconcile(root, &id, "out", "approved", &cancel));
    CHECK(mu_repository_reconcile(root, &id, "out", "other", &cancel));
    ++id.inode;
    CHECK(mu_repository_reconcile(root, &id, "out", "approved", &cancel));
    CHECK(!unlink("out") && !rmdir("work") && !rmdir("scratch") && !chdir("/") && !rmdir(root));
    return 0;
}
